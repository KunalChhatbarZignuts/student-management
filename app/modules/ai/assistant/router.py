import logging
import uuid

from fastapi import APIRouter, Depends, File, Query, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.core.constants import UserRole
from app.dependencies import get_db, require_roles
from app.modules.ai.assistant.repository import AssistantRepository
from app.modules.students.models import Student
from app.modules.users.models import User
from app.modules.ai.assistant.schemas import (
    ChatQueryRequest,
    ChatQueryResponse,
    ConversationDetailResponse,
    ConversationSummary,
    CreateConversationRequest,
    SuggestionCard,
    UpdateConversationRequest,
    QuizGenerationRequest,
    QuizGenerationResponse,
    QuizSubmissionRequest,
    QuizEvaluationResponse,
    FlashcardDeckResponse,
    ExamPrepPlanResponse,
    ImageQuestionResponse,
    DocumentSummaryResponse,
    GrammarEvaluationRequest,
    GrammarEvaluationResponse,
    DebateRoundRequest,
    DebateRoundResponse,
    ConceptMapResponse,
    ClassTopicNotesResponse,
    MorningBriefingResponse,
    DailyChallengeResponse,
    CareerDiscoveryResponse,
    ActionExecutionRequest,
    AudioTranscriptionResponse,
)
from app.modules.ai.assistant import service as ai_assistant_service
from app.modules.ai.learning import academic_service as ai_academic_service
from app.modules.ai.assistant.interactive_service import ai_interactive_service
from app.modules.ai.assistant.proactive_service import ai_proactive_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/student/assistant", tags=["AI Student Assistant"])


def _get_current_student(current_user: User, db: Session) -> Student:
    """Resolves authenticated student profile or raises 404."""
    return AssistantRepository.get_student_by_user_or_404(db, current_user.id)


@router.post(
    "/chat",
    response_model=ChatQueryResponse,
    summary="Submit a query to the AI Student Assistant",
)
async def chat_with_assistant(
    payload: ChatQueryRequest,
    current_user: User = Depends(require_roles(UserRole.STUDENT.value, UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Processes student query using intelligent intent detection and verified school tools."""
    student = _get_current_student(current_user, db)

    # If streaming is requested
    if payload.stream:
        stream_gen = ai_assistant_service.stream_assistant_chat(
            student=student,
            message=payload.message,
            conversation_id=payload.conversation_id,
            db=db,
        )
        return StreamingResponse(stream_gen, media_type="text/event-stream")

    # Standard JSON response
    result = ai_assistant_service.process_assistant_chat(
        student=student,
        message=payload.message,
        conversation_id=payload.conversation_id,
        db=db,
    )
    return ChatQueryResponse(
        conversation_id=result["conversation_id"],
        message_id=result["message_id"],
        content=result["content"],
        tools_used=result["tools_used"],
        action_links=result["action_links"],
        created_at=result["created_at"],
    )


@router.get(
    "/conversations",
    response_model=list[ConversationSummary],
    summary="List authenticated student's conversation sessions",
)
def list_student_conversations(
    current_user: User = Depends(require_roles(UserRole.STUDENT.value, UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    student = _get_current_student(current_user, db)
    return ai_assistant_service.list_conversations(student.id, db)


@router.post(
    "/conversations",
    response_model=ConversationSummary,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new conversation session",
)
def create_new_conversation(
    payload: CreateConversationRequest,
    current_user: User = Depends(require_roles(UserRole.STUDENT.value, UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    student = _get_current_student(current_user, db)
    conv = ai_assistant_service.create_conversation(student.id, title=payload.title, db=db)
    return ConversationSummary(
        id=conv.id,
        title=conv.title,
        last_message_preview=None,
        message_count=0,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
    )


@router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationDetailResponse,
    summary="Retrieve full message thread for a conversation",
)
def get_conversation_thread(
    conversation_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.STUDENT.value, UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    student = _get_current_student(current_user, db)
    return ai_assistant_service.get_conversation_detail_or_404(student.id, conversation_id, db)


@router.patch(
    "/conversations/{conversation_id}",
    summary="Rename a conversation session",
)
def rename_student_conversation(
    conversation_id: uuid.UUID,
    payload: UpdateConversationRequest,
    current_user: User = Depends(require_roles(UserRole.STUDENT.value, UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    student = _get_current_student(current_user, db)
    return ai_assistant_service.rename_conversation_or_404(student.id, conversation_id, payload.title, db)


@router.delete(
    "/conversations/{conversation_id}",
    summary="Delete a conversation session and all its messages",
)
def delete_student_conversation(
    conversation_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.STUDENT.value, UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    student = _get_current_student(current_user, db)
    return ai_assistant_service.delete_conversation_or_404(student.id, conversation_id, db)


@router.get(
    "/suggestions",
    response_model=list[SuggestionCard],
    summary="Get contextual question suggestion cards",
)
def get_question_suggestions(
    current_user: User = Depends(require_roles(UserRole.STUDENT.value, UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
):
    """Returns functional starter prompt cards for students."""
    return [SuggestionCard(**card) for card in ai_assistant_service.get_starter_suggestions()]


# ===========================================================================
# Consolidated Unified Gateways: Insights & Actions
# ===========================================================================

@router.get(
    "/insights",
    summary="Unified query dispatcher for student academic, proactive, and study insights",
)
def get_student_assistant_insights(
    type: str = Query(..., description="Insight type: briefing, daily-challenge, career-discovery, exam-prep, concept-map, class-notes, suggestions"),
    subject: str | None = Query(None, description="Optional subject filter"),
    topic: str | None = Query(None, description="Optional topic for concept map"),
    interests: str | None = Query(None, description="Optional interests for career discovery"),
    current_user: User = Depends(require_roles(UserRole.STUDENT.value, UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Consolidated high-performance gateway delivering read-only student academic and proactive intelligence."""
    student = _get_current_student(current_user, db)
    return ai_assistant_service.dispatch_assistant_insights(
        insight_type=type,
        student=student,
        subject=subject,
        topic=topic,
        interests=interests,
        db=db,
    )


@router.post(
    "/action",
    summary="Unified execution dispatcher for academic quizzes, flashcards, homework hints, language, and debate",
)
def execute_student_assistant_action(
    payload: ActionExecutionRequest,
    current_user: User = Depends(require_roles(UserRole.STUDENT.value, UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Consolidated action gateway executing interactive learning tasks in a single endpoint."""
    student = _get_current_student(current_user, db)
    return ai_assistant_service.dispatch_assistant_action(
        action=payload.action,
        payload=payload.payload,
        student=student,
    )


# ===========================================================================
# Release 2: Academic Intelligence Endpoints
# ===========================================================================

@router.post(
    "/upload-image",
    response_model=ImageQuestionResponse,
    summary="Upload image of a textbook question, diagram, or handwritten problem",
)
async def upload_image_question(
    file: UploadFile = File(...),
    current_user: User = Depends(require_roles(UserRole.STUDENT.value, UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Analyzes an uploaded problem photo using Gemini 1.5 Flash Vision OCR with pedagogical solutions."""
    student = _get_current_student(current_user, db)
    contents = await file.read()
    return ai_assistant_service.analyze_uploaded_image_question(
        student=student,
        content_type=file.content_type,
        filename=file.filename,
        contents=contents,
    )


@router.post(
    "/upload-document",
    response_model=DocumentSummaryResponse,
    summary="Upload study notes or PDF document for summarization and key definition extraction",
)
async def upload_document_notes(
    file: UploadFile = File(...),
    current_user: User = Depends(require_roles(UserRole.STUDENT.value, UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Extracts text from uploaded study document in-memory, generating summaries and citations."""
    student = _get_current_student(current_user, db)
    contents = await file.read()
    return ai_assistant_service.summarize_uploaded_document(
        student=student,
        filename=file.filename,
        contents=contents,
    )


@router.post(
    "/quiz/generate",
    response_model=QuizGenerationResponse,
    summary="Generate curriculum-aligned practice questions",
)
def generate_academic_quiz(
    payload: QuizGenerationRequest,
    current_user: User = Depends(require_roles(UserRole.STUDENT.value, UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Generates 1 to 10 questions for a given subject and chapter with Socratic hints."""
    _get_current_student(current_user, db)
    return ai_academic_service.generate_quiz(
        subject_name=payload.subject_name,
        chapter_title=payload.chapter_title,
        difficulty=payload.difficulty,
        question_count=payload.question_count,
    )


@router.post(
    "/quiz/evaluate",
    response_model=QuizEvaluationResponse,
    summary="Submit answers for evaluation and pedagogical feedback",
)
def evaluate_academic_quiz(
    payload: QuizSubmissionRequest,
    current_user: User = Depends(require_roles(UserRole.STUDENT.value, UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Evaluates student quiz choices, returning scores and conceptual error explanations."""
    _get_current_student(current_user, db)
    return ai_academic_service.evaluate_quiz(
        quiz_id=payload.quiz_id,
        answers=payload.answers,
    )


@router.post(
    "/flashcards/generate",
    response_model=FlashcardDeckResponse,
    summary="Generate revision flashcards for a chapter or subject",
)
def generate_academic_flashcards(
    subject_name: str = Query(..., description="Subject name"),
    chapter_title: str | None = Query(None, description="Optional chapter or topic title"),
    card_count: int = Query(4, ge=1, le=10, description="Number of flashcards"),
    current_user: User = Depends(require_roles(UserRole.STUDENT.value, UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Generates flashcards with front (term/concept), back (definition/formula), and hint."""
    _get_current_student(current_user, db)
    return ai_academic_service.generate_flashcards(
        subject_name=subject_name,
        chapter_title=chapter_title,
        card_count=card_count,
    )


@router.get(
    "/exam-prep",
    response_model=ExamPrepPlanResponse,
    summary="Generate countdown revision checklist for upcoming examination",
)
def get_exam_prep_checklist(
    subject_name: str | None = Query(None, description="Optional target subject"),
    current_user: User = Depends(require_roles(UserRole.STUDENT.value, UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Generates structured daily revision checklist based on verified scheduled examinations."""
    student = _get_current_student(current_user, db)
    return ai_academic_service.generate_exam_prep_plan(
        student=student,
        subject_name=subject_name,
        db=db,
    )


@router.post(
    "/homework-hint",
    summary="Get Socratic step-by-step guidance on a homework problem without cheating",
)
def get_socratic_homework_guidance(
    problem_text: str = Query(..., min_length=3, max_length=2000, description="Homework question text"),
    current_user: User = Depends(require_roles(UserRole.STUDENT.value, UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Returns 3-step pedagogical breakdown: Key Concept -> Formula -> Guiding Question."""
    student = _get_current_student(current_user, db)
    grade = getattr(student, "class_name", "Grade 10")
    return ai_academic_service.solve_homework_socratic(
        problem_text=problem_text,
        grade_level=grade,
    )


# ============================================================================
# RELEASE 3: INTERACTIVE AI ENDPOINTS (Language, Debate, Concept Map, Notes)
# ============================================================================

@router.post(
    "/language/evaluate",
    response_model=GrammarEvaluationResponse,
    summary="Evaluate English sentence grammar, CEFR rating, and vocabulary upgrades",
)
def evaluate_language_grammar(
    payload: GrammarEvaluationRequest,
    current_user: User = Depends(require_roles(UserRole.STUDENT.value, UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Analyzes student English expression and provides pedagogical corrections."""
    student = _get_current_student(current_user, db)
    grade = payload.target_grade_level or getattr(student, "class_name", "Grade 10")
    return ai_interactive_service.evaluate_grammar(payload.student_text, student_grade=grade)


@router.post(
    "/debate/round",
    response_model=DebateRoundResponse,
    summary="Progress structured 3-round constructive debate session",
)
def submit_debate_round(
    payload: DebateRoundRequest,
    current_user: User = Depends(require_roles(UserRole.STUDENT.value, UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Evaluates student's argument, presents counter-points, and tracks 3-round debate."""
    _get_current_student(current_user, db)
    return ai_interactive_service.progress_debate_round(
        topic=payload.topic,
        stance=payload.stance,
        current_round=payload.current_round,
        student_argument=payload.student_argument,
    )


@router.get(
    "/concept-map",
    response_model=ConceptMapResponse,
    summary="Generate 2D interactive concept map for a subject topic",
)
def get_interactive_concept_map(
    topic: str = Query(..., min_length=2, max_length=150, description="Topic name to map"),
    subject_name: str | None = Query(None, description="Optional subject"),
    current_user: User = Depends(require_roles(UserRole.STUDENT.value, UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Generates visual concept nodes, relationships, and takeaways."""
    student = _get_current_student(current_user, db)
    grade = getattr(student, "class_name", "Grade 10")
    return ai_interactive_service.generate_concept_map(
        topic=topic,
        subject=subject_name,
        grade_level=grade,
    )


@router.get(
    "/class-notes",
    response_model=ClassTopicNotesResponse,
    summary="Get structured revision notes for today's classes and topics",
)
def get_class_lecture_notes(
    subject_name: str | None = Query(None, description="Optional subject filter"),
    current_user: User = Depends(require_roles(UserRole.STUDENT.value, UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Produces structured lecture takeaways grounded in timetable and curriculum."""
    student = _get_current_student(current_user, db)
    return ai_interactive_service.generate_class_topic_notes(
        db=db,
        student_id=student.id,
        subject_name=subject_name,
    )


# ============================================================================
# RELEASE 4: PROACTIVE AI ENDPOINTS (Briefing, Daily Challenge, Careers)
# ============================================================================

@router.get(
    "/briefing",
    response_model=MorningBriefingResponse,
    summary="Get proactive daily morning briefing digest for student",
)
def get_student_morning_briefing(
    current_user: User = Depends(require_roles(UserRole.STUDENT.value, UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Combines timetable, exams, fees, and calendar notice into daily briefing."""
    student = _get_current_student(current_user, db)
    return ai_proactive_service.generate_morning_briefing(db, student.id)


@router.get(
    "/daily-challenge",
    response_model=DailyChallengeResponse,
    summary="Get today's 1-minute curriculum brain teaser question",
)
def get_todays_daily_challenge(
    current_user: User = Depends(require_roles(UserRole.STUDENT.value, UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Returns rotating daily challenge question with hint and explanation."""
    student = _get_current_student(current_user, db)
    return ai_proactive_service.get_daily_challenge(db, student.id)


@router.get(
    "/career-discovery",
    response_model=CareerDiscoveryResponse,
    summary="Get tailored career pathways matching academic strengths and interests",
)
def get_student_career_discovery(
    interests: str | None = Query(None, description="Optional stated interests (e.g., technology, medicine)"),
    current_user: User = Depends(require_roles(UserRole.STUDENT.value, UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Recommends university majors, skills, and industry career pathways."""
    student = _get_current_student(current_user, db)
    return ai_proactive_service.discover_career_pathways(
        db=db,
        student_id=student.id,
        interests=interests,
    )


@router.post(
    "/transcribe-audio",
    response_model=AudioTranscriptionResponse,
    summary="Transcribe student voice audio recording to English text",
)
async def transcribe_student_audio(
    file: UploadFile = File(...),
    current_user: User = Depends(require_roles(UserRole.STUDENT.value, UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value)),
    db: Session = Depends(get_db),
):
    """Converts student voice audio recording to transcribed text with fallback support."""
    _get_current_student(current_user, db)

    audio_bytes = await file.read()
    result = ai_assistant_service.transcribe_uploaded_audio(
        content_type=file.content_type,
        audio_bytes=audio_bytes,
    )
    return AudioTranscriptionResponse(
        transcript=result.get("transcript", ""),
        confidence=result.get("confidence", 1.0),
        source=result.get("source", "server_transcription"),
    )


from pydantic import BaseModel, Field


class RoleChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)


class RoleChatResponse(BaseModel):
    reply: str
    role: str
    provider: str


@router.post(
    "/chat",
    response_model=RoleChatResponse,
    summary="Role-aware LLM chat assistant for admin, teacher, student, and parent",
)
def role_aware_llm_chat(
    payload: RoleChatRequest,
    current_user: User = Depends(
        require_roles(
            UserRole.STUDENT.value,
            UserRole.TEACHER.value,
            UserRole.ADMIN.value,
            UserRole.SUPER_ADMIN.value,
            UserRole.PARENT.value,
        )
    ),
    db: Session = Depends(get_db),
):
    """Unified role-aware LLM chat endpoint grounded with live database data."""
    from app.config import settings
    from app.modules.ai.db_context import build_live_db_context
    from app.modules.ai.llm_client import generate_completion

    role = current_user.role
    role_prompts = {
        "super_admin": "You are an AI School Operations Assistant for a Super Admin. Answer strictly using the verified live database records provided below when present.",
        "admin": "You are an AI School Operations Assistant for a School Admin. Answer strictly using the verified live database records provided below when present.",
        "teacher": "You are an AI Teaching Assistant. Answer strictly using the verified live database records provided below when present.",
        "student": "You are an AI Personal Learning Assistant for a student. Help with study plans, homework, and exam prep concisely.",
        "parent": "You are an AI Parent Portal Assistant. Help parents understand attendance, fees, and academic progress concisely.",
    }
    system_prompt = role_prompts.get(role, role_prompts["student"])

    db_context, direct_answer = build_live_db_context(payload.message, role, db)
    if db_context:
        system_prompt = f"{system_prompt}\n\nVerified Live Database Context:\n{db_context}"

    llm_reply = generate_completion(
        messages=[{"role": "user", "content": payload.message}],
        system_prompt=system_prompt,
        max_tokens=512,
        temperature=0.3 if db_context else 0.6,
    )
    if llm_reply:
        return RoleChatResponse(reply=llm_reply.strip(), role=role, provider=settings.LLM_PROVIDER)

    if direct_answer:
        return RoleChatResponse(reply=direct_answer, role=role, provider="database")

    return RoleChatResponse(
        reply=f"[{role.upper()} Assistant] LLM is currently offline; deterministic mode active. You asked: {payload.message}",
        role=role,
        provider="deterministic",
    )





