"""Real-time WebSocket hub handler for Online Classroom feed and room sessions."""

import time
import uuid

from fastapi import WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session

from app.modules.online_classroom.models import OnlineClassStatus
from app.modules.online_classroom.service import OnlineClassroomService
from app.modules.online_classroom.ws_manager import ws_manager


async def handle_feed_websocket(websocket: WebSocket, client_id: str) -> None:
    """Handle dashboard global feed WebSocket lifecycle."""
    await ws_manager.connect_global(client_id, websocket)
    try:
        while True:
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text("pong")
    except (WebSocketDisconnect, Exception):
        ws_manager.disconnect_global(client_id)


async def _disconnect_room_client(class_id: uuid.UUID, client_id: str) -> None:
    left_meta = ws_manager.disconnect(class_id, client_id)
    if left_meta:
        await ws_manager.broadcast(
            class_id,
            {"type": "USER_LEFT", "payload": left_meta},
        )
        if left_meta.get("role") == "TEACHER":
            await ws_manager.broadcast(
                class_id,
                {
                    "type": "TEACHER_DISCONNECTED",
                    "payload": {
                        "teacher_name": left_meta.get("name", "Instructor"),
                        "grace_period_seconds": 60,
                    },
                },
            )


async def handle_classroom_websocket(
    websocket: WebSocket,
    class_id: uuid.UUID,
    client_id: str,
    db: Session,
) -> None:
    """Handle room whiteboard, chat, waiting-room, poll, and WebRTC signaling WebSocket session."""
    cls_record = OnlineClassroomService.get_online_class_record(db, class_id)
    if cls_record and cls_record.status in (OnlineClassStatus.COMPLETED.value, OnlineClassStatus.CANCELLED.value):
        await websocket.accept()
        await websocket.send_json({
            "type": "CLASS_ENDED",
            "payload": {"reason": f"Class has already {cls_record.status.lower()}"},
        })
        await websocket.close(code=4403, reason="Class has concluded")
        return

    await ws_manager.connect(class_id, client_id, websocket)
    try:
        while True:
            data = await websocket.receive_json()
            msg_type = data.get("type") or data.get("event_type")

            if msg_type == "JOIN_ROOM":
                payload = data.get("payload") or data.get("data") or {}
                raw_name = payload.get("name")
                student_user_id = payload.get("user_id") or payload.get("id") or client_id
                resolved_name = (
                    OnlineClassroomService.resolve_ws_participant_name(db, student_user_id, raw_name)
                    if db
                    else (raw_name or "Student")
                )

                meta = {
                    "client_id": client_id,
                    "id": payload.get("id", client_id),
                    "user_id": str(student_user_id),
                    "name": resolved_name,
                    "role": payload.get("role", "STUDENT"),
                }

                if (
                    ws_manager.is_waiting_room_enabled(class_id)
                    and meta.get("role") == "STUDENT"
                    and not ws_manager.is_user_admitted(class_id, str(student_user_id))
                ):
                    ws_manager.add_to_waiting_room(class_id, client_id, meta)
                    await websocket.send_json({
                        "type": "WAITING_ROOM_STATUS",
                        "payload": {
                            "status": "WAITING",
                            "message": "Waiting for instructor to admit you to the classroom...",
                        },
                    })
                    await ws_manager.broadcast(
                        class_id,
                        {
                            "type": "STUDENT_KNOCKING",
                            "payload": {
                                **meta,
                                "waiting_count": len(ws_manager.get_waiting_room_students(class_id)),
                            },
                        },
                        exclude_client_id=client_id,
                    )
                    continue

                await ws_manager.register_client_meta(class_id, client_id, meta)
                await websocket.send_json({
                    "type": "WAITING_ROOM_STATUS",
                    "payload": {"status": "ADMITTED"},
                })
                participants = ws_manager.get_room_participants(class_id)
                await websocket.send_json({
                    "type": "ROOM_ROSTER",
                    "payload": {
                        "participants": participants,
                        "viewer_count": len([p for p in participants if p.get("role") == "STUDENT"]),
                    },
                })

                if cls_record:
                    await websocket.send_json({
                        "type": "PERMISSIONS_UPDATED",
                        "payload": {
                            "allow_student_mic": cls_record.allow_student_mic,
                            "allow_student_cam": cls_record.allow_student_cam,
                            "allow_student_chat": cls_record.allow_student_chat,
                            "allow_student_whiteboard": cls_record.allow_student_whiteboard,
                        },
                    })

                current_page = ws_manager.get_whiteboard_current_page(class_id)
                if ws_manager.get_whiteboard_state(class_id):
                    await websocket.send_json({
                        "type": "WHITEBOARD_STATE",
                        "payload": {"isOpen": True, "page_index": current_page},
                        "data": {"is_open": True, "isOpen": True, "page_index": current_page},
                    })
                strokes = ws_manager.get_whiteboard_history(class_id, current_page)
                if strokes:
                    await websocket.send_json({
                        "type": "WHITEBOARD_HISTORY",
                        "payload": {"strokes": strokes, "page_index": current_page},
                        "data": {"strokes": strokes, "page_index": current_page},
                    })

                active_poll = ws_manager.get_poll(class_id)
                if active_poll and active_poll.get("is_active"):
                    await websocket.send_json({
                        "type": "POLL_STARTED",
                        "payload": active_poll,
                    })

                hand_queue = ws_manager.get_hand_raises(class_id)
                if hand_queue:
                    await websocket.send_json({
                        "type": "HAND_RAISE_QUEUE",
                        "payload": {"queue": hand_queue},
                    })

                await ws_manager.broadcast(
                    class_id,
                    {"type": "USER_JOINED", "payload": meta},
                    exclude_client_id=client_id,
                )
                if meta.get("role") == "TEACHER":
                    await ws_manager.broadcast(
                        class_id,
                        {
                            "type": "TEACHER_RECONNECTED",
                            "payload": {"teacher_name": resolved_name},
                        },
                    )
            elif msg_type == "GET_ROSTER":
                participants = ws_manager.get_room_participants(class_id)
                await websocket.send_json({
                    "type": "ROOM_ROSTER",
                    "payload": {
                        "participants": participants,
                        "viewer_count": len([p for p in participants if p.get("role") == "STUDENT"]),
                    },
                })
                if cls_record:
                    await websocket.send_json({
                        "type": "PERMISSIONS_UPDATED",
                        "payload": {
                            "allow_student_mic": cls_record.allow_student_mic,
                            "allow_student_cam": cls_record.allow_student_cam,
                            "allow_student_chat": cls_record.allow_student_chat,
                            "allow_student_whiteboard": cls_record.allow_student_whiteboard,
                        },
                    })
            elif msg_type == "PING":
                await websocket.send_json({"type": "PONG", "payload": data.get("payload", {})})
            elif msg_type == "LATENCY_PING":
                await websocket.send_json({
                    "type": "LATENCY_PONG",
                    "payload": {
                        "client_timestamp": data.get("payload", {}).get("timestamp"),
                        "server_timestamp": int(time.time() * 1000),
                    },
                })
            elif msg_type == "UPDATE_PERMISSIONS":
                payload = data.get("payload") or {}
                perm_payload = OnlineClassroomService.apply_ws_permission_update(
                    db, cls_record if db else None, payload
                )
                await ws_manager.broadcast(
                    class_id,
                    {"type": "PERMISSIONS_UPDATED", "payload": perm_payload},
                )
            elif msg_type == "TOGGLE_WAITING_ROOM":
                payload = data.get("payload") or {}
                enabled = bool(payload.get("enabled", True))
                ws_manager.set_waiting_room_enabled(class_id, enabled)
                await ws_manager.broadcast(
                    class_id,
                    {"type": "WAITING_ROOM_CONFIG", "payload": {"enabled": enabled}},
                )
            elif msg_type == "GET_WAITING_ROOM":
                waiting = ws_manager.get_waiting_room_students(class_id)
                await websocket.send_json({
                    "type": "WAITING_ROOM_LIST",
                    "payload": {"students": waiting, "count": len(waiting)},
                })
            elif msg_type == "ADMIT_STUDENT":
                payload = data.get("payload") or {}
                target_client = payload.get("client_id")
                if target_client:
                    admitted_meta = ws_manager.admit_student(class_id, target_client)
                    if admitted_meta:
                        await ws_manager.register_client_meta(class_id, target_client, admitted_meta)
                        await ws_manager.send_to_client(
                            class_id,
                            target_client,
                            {"type": "WAITING_ROOM_STATUS", "payload": {"status": "ADMITTED"}},
                        )
                        current_page = ws_manager.get_whiteboard_current_page(class_id)
                        strokes = ws_manager.get_whiteboard_history(class_id, current_page)
                        if strokes:
                            await ws_manager.send_to_client(
                                class_id,
                                target_client,
                                {"type": "WHITEBOARD_HISTORY", "payload": {"strokes": strokes, "page_index": current_page}},
                            )
                        await ws_manager.broadcast(
                            class_id,
                            {"type": "USER_JOINED", "payload": admitted_meta},
                        )
                        waiting = ws_manager.get_waiting_room_students(class_id)
                        await websocket.send_json({
                            "type": "WAITING_ROOM_LIST",
                            "payload": {"students": waiting, "count": len(waiting)},
                        })
            elif msg_type == "DENY_STUDENT":
                payload = data.get("payload") or {}
                target_client = payload.get("client_id")
                if target_client:
                    ws_manager.deny_student(class_id, target_client)
                    await ws_manager.send_to_client(
                        class_id,
                        target_client,
                        {
                            "type": "WAITING_ROOM_STATUS",
                            "payload": {
                                "status": "DENIED",
                                "message": "Admission request was not approved by instructor.",
                            },
                        },
                    )
                    waiting = ws_manager.get_waiting_room_students(class_id)
                    await websocket.send_json({
                        "type": "WAITING_ROOM_LIST",
                        "payload": {"students": waiting, "count": len(waiting)},
                    })
            elif msg_type == "POLL_CREATE":
                payload = data.get("payload") or {}
                poll_rec = ws_manager.create_poll(class_id, payload)
                await ws_manager.broadcast(
                    class_id,
                    {"type": "POLL_STARTED", "payload": poll_rec},
                )
            elif msg_type == "POLL_VOTE":
                payload = data.get("payload") or {}
                u_id = payload.get("user_id") or client_id
                opt_idx = int(payload.get("option_index", 0))
                updated_poll = ws_manager.vote_poll(class_id, str(u_id), opt_idx)
                if updated_poll:
                    await ws_manager.broadcast(
                        class_id,
                        {"type": "POLL_UPDATED", "payload": updated_poll},
                    )
            elif msg_type == "POLL_CLOSE":
                closed_poll = ws_manager.close_poll(class_id)
                if closed_poll:
                    await ws_manager.broadcast(
                        class_id,
                        {"type": "POLL_CLOSED", "payload": closed_poll},
                    )
            elif msg_type == "HAND_RAISE":
                payload = data.get("payload") or {}
                h_queue = ws_manager.raise_hand(class_id, payload)
                await ws_manager.broadcast(
                    class_id,
                    {"type": "HAND_RAISE_QUEUE", "payload": {"queue": h_queue}},
                )
            elif msg_type == "HAND_LOWER":
                payload = data.get("payload") or {}
                target_user = payload.get("student_id") or payload.get("id") or client_id
                h_queue = ws_manager.lower_hand(class_id, str(target_user))
                await ws_manager.broadcast(
                    class_id,
                    {"type": "HAND_RAISE_QUEUE", "payload": {"queue": h_queue}},
                )
            elif msg_type == "WHITEBOARD_PAGE_CHANGE":
                payload = data.get("payload") or {}
                page_idx = int(payload.get("page_index", 0))
                ws_manager.set_whiteboard_current_page(class_id, page_idx)
                strokes = ws_manager.get_whiteboard_history(class_id, page_idx)
                await ws_manager.broadcast(
                    class_id,
                    {
                        "type": "WHITEBOARD_PAGE_CHANGED",
                        "payload": {"page_index": page_idx, "strokes": strokes},
                    },
                )
            elif msg_type in ("WEBRTC_OFFER", "WEBRTC_ANSWER", "ICE_CANDIDATE"):
                target_client_id = data.get("target_client_id") or data.get("to")
                data["from"] = client_id
                data["sender_client_id"] = client_id
                if target_client_id:
                    await ws_manager.send_to_client(class_id, target_client_id, data)
                else:
                    await ws_manager.broadcast(class_id, data, exclude_client_id=client_id)
            elif msg_type == "WHITEBOARD_STATE":
                wb_data = data.get("payload") or data.get("data") or {}
                is_open = wb_data.get("isOpen", wb_data.get("is_open", False))
                ws_manager.set_whiteboard_state(class_id, bool(is_open))
                await ws_manager.broadcast(class_id, data)
            elif msg_type in ("WHITEBOARD_DRAW", "WHITEBOARD_SHAPE", "WHITEBOARD_STROKE"):
                stroke = data.get("payload") or data.get("data")
                page_idx = int(data.get("page_index", data.get("payload", {}).get("page_index", 0)))
                if stroke:
                    ws_manager.add_whiteboard_stroke(class_id, stroke, page_index=page_idx)
                await ws_manager.broadcast(class_id, data, exclude_client_id=client_id)
            elif msg_type == "WHITEBOARD_CLEAR":
                page_idx = data.get("page_index", data.get("payload", {}).get("page_index"))
                ws_manager.clear_whiteboard(class_id, page_index=page_idx)
                await ws_manager.broadcast(class_id, data, exclude_client_id=client_id)
            elif msg_type == "KICK_PARTICIPANT":
                payload = data.get("payload") or data.get("data") or {}
                target_client = (
                    payload.get("target_client_id")
                    or payload.get("client_id")
                    or payload.get("student_id")
                    or payload.get("id")
                )
                reason = payload.get("reason", "Removed by instructor")
                if target_client:
                    await ws_manager.kick_client(class_id, str(target_client), reason)
            elif msg_type == "MUTE_ALL":
                for _cid, cm in ws_manager.clients_meta.get(class_id, {}).items():
                    if cm.get("role") == "STUDENT":
                        cm["isMicOn"] = False
                        cm["isMicAllowed"] = False
                await ws_manager.broadcast(
                    class_id,
                    {
                        "type": "MUTE_ALL",
                        "payload": {
                            "lock_mic": True,
                            "reason": "The host has muted and locked all student microphones",
                        },
                    },
                )
            elif msg_type in ("MUTE_STUDENT", "ALLOW_STUDENT_MIC"):
                payload = data.get("payload") or data.get("data") or {}
                target_id = str(
                    payload.get("target_id")
                    or payload.get("student_id")
                    or payload.get("client_id")
                    or payload.get("id")
                    or ""
                )
                target_client_id, meta = ws_manager.resolve_client_info(class_id, target_id)
                payload_meta = meta or {}
                resolved_user_id = str(payload_meta.get("user_id") or target_id)
                resolved_student_id = str(payload_meta.get("student_id") or payload_meta.get("id") or target_id)
                resolved_client_id = str(target_client_id or target_id)
                resolved_name = str(payload_meta.get("name") or "")

                is_mute = msg_type == "MUTE_STUDENT"
                if (
                    target_client_id
                    and class_id in ws_manager.clients_meta
                    and target_client_id in ws_manager.clients_meta[class_id]
                ):
                    if is_mute:
                        ws_manager.clients_meta[class_id][target_client_id]["isMicOn"] = False
                        ws_manager.clients_meta[class_id][target_client_id]["isMicAllowed"] = False
                    else:
                        ws_manager.clients_meta[class_id][target_client_id]["isMicAllowed"] = True

                extra_fields = (
                    {
                        "lock_mic": True,
                        "reason": payload.get(
                            "reason", "Your microphone was muted and locked by the meeting host"
                        ),
                    }
                    if is_mute
                    else {
                        "allow_mic": True,
                        "reason": "The instructor has permitted you to unmute your microphone",
                    }
                )
                await ws_manager.broadcast(
                    class_id,
                    {
                        "type": msg_type,
                        "payload": {
                            "target_id": target_id,
                            "client_id": resolved_client_id,
                            "user_id": resolved_user_id,
                            "student_id": resolved_student_id,
                            "name": resolved_name,
                            **extra_fields,
                        },
                    },
                )
            elif msg_type == "MEDIA_STATE":
                payload = data.get("payload") or data.get("data") or {}
                is_mic = payload.get("isMicOn", payload.get("is_mic_on"))
                is_cam = payload.get("isCameraOn", payload.get("is_cam_on"))
                if class_id in ws_manager.clients_meta and client_id in ws_manager.clients_meta[class_id]:
                    if is_mic is not None:
                        ws_manager.clients_meta[class_id][client_id]["isMicOn"] = bool(is_mic)
                    if is_cam is not None:
                        ws_manager.clients_meta[class_id][client_id]["isCameraOn"] = bool(is_cam)
                meta = ws_manager.clients_meta.get(class_id, {}).get(client_id, {})
                await ws_manager.broadcast(
                    class_id,
                    {
                        "type": "PARTICIPANT_MEDIA_STATE",
                        "payload": {
                            "client_id": client_id,
                            "id": meta.get("id", client_id),
                            "user_id": meta.get("user_id"),
                            "student_id": meta.get("student_id"),
                            "name": meta.get("name"),
                            "isMicOn": is_mic if is_mic is not None else False,
                            "isCameraOn": is_cam if is_cam is not None else False,
                        },
                    },
                    exclude_client_id=client_id,
                )
            elif msg_type == "RECORDING_STATE":
                await ws_manager.broadcast(class_id, data)
            elif msg_type == "CHAT_MESSAGE":
                data["sender_client_id"] = client_id
                data["from"] = client_id
                await ws_manager.broadcast(class_id, data, exclude_client_id=client_id)
            else:
                await ws_manager.broadcast(class_id, data)
    except (WebSocketDisconnect, Exception):
        await _disconnect_room_client(class_id, client_id)
