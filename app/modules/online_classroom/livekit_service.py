"""LiveKit meeting token generation service delegating JWT signing to the video integration adapter."""

import logging
import uuid

from app.config import settings
from app.integrations.video import create_livekit_jwt
from app.modules.online_classroom.schemas import MeetingTokenResponse
from app.modules.students.models import Student
from app.modules.teachers.models import Teacher
from app.modules.users.models import User

logger = logging.getLogger(__name__)


class LiveKitTokenService:
    @staticmethod
    def generate_teacher_token(
        class_id: uuid.UUID,
        room_name: str,
        user: User,
        teacher: Teacher,
        duration_minutes: int = 60,
    ) -> MeetingTokenResponse:
        identity = str(user.id)
        name = f"{teacher.first_name} {teacher.last_name}"
        ttl = max(60, duration_minutes + 60)
        metadata = {
            "role": "TEACHER",
            "class_id": str(class_id),
            "teacher_id": str(teacher.id),
        }

        jwt_token, expires_at = create_livekit_jwt(
            identity=identity,
            name=name,
            room=room_name,
            can_publish=True,
            can_subscribe=True,
            can_publish_data=True,
            room_admin=True,
            metadata=metadata,
            ttl_minutes=ttl,
        )

        logger.info(f"Generated teacher token for class {class_id} (identity={identity})")
        return MeetingTokenResponse(
            token=jwt_token,
            livekit_url=settings.LIVEKIT_URL,
            room_name=room_name,
            participant_identity=identity,
            participant_name=name,
            participant_role="TEACHER",
            expires_at=expires_at,
        )

    @staticmethod
    def generate_student_token(
        class_id: uuid.UUID,
        room_name: str,
        user: User,
        student: Student,
        duration_minutes: int = 60,
        allow_mic: bool = True,
        allow_cam: bool = True,
        allow_chat: bool = True,
    ) -> MeetingTokenResponse:
        identity = str(user.id)
        name = f"{student.first_name} {student.last_name}"
        ttl = max(60, duration_minutes + 60)
        metadata = {
            "role": "STUDENT_VIEWER",
            "class_id": str(class_id),
            "student_id": str(student.id),
            "student_code": student.student_code,
            "allow_mic": False,
            "allow_cam": False,
            "allow_chat": allow_chat,
        }

        jwt_token, expires_at = create_livekit_jwt(
            identity=identity,
            name=name,
            room=room_name,
            can_publish=False,
            can_subscribe=True,
            can_publish_data=allow_chat,
            room_admin=False,
            metadata=metadata,
            ttl_minutes=ttl,
        )

        logger.info(f"Generated student token for class {class_id} (student={student.student_code})")
        return MeetingTokenResponse(
            token=jwt_token,
            livekit_url=settings.LIVEKIT_URL,
            room_name=room_name,
            participant_identity=identity,
            participant_name=name,
            participant_role="STUDENT",
            expires_at=expires_at,
        )

    @staticmethod
    def generate_observer_token(
        class_id: uuid.UUID,
        room_name: str,
        user: User,
        duration_minutes: int = 60,
    ) -> MeetingTokenResponse:
        identity = str(user.id)
        name = "Administrator (Observer)"
        ttl = max(60, duration_minutes + 60)
        metadata = {
            "role": "ADMIN_OBSERVER",
            "class_id": str(class_id),
            "user_id": str(user.id),
        }

        jwt_token, expires_at = create_livekit_jwt(
            identity=identity,
            name=name,
            room=room_name,
            can_publish=False,
            can_subscribe=True,
            can_publish_data=False,
            room_admin=False,
            metadata=metadata,
            ttl_minutes=ttl,
        )

        logger.info(f"Generated admin observer token for class {class_id} (identity={identity})")
        return MeetingTokenResponse(
            token=jwt_token,
            livekit_url=settings.LIVEKIT_URL,
            room_name=room_name,
            participant_identity=identity,
            participant_name=name,
            participant_role="ADMIN_OBSERVER",
            expires_at=expires_at,
        )
