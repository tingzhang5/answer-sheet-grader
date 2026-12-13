from typing import Any, Literal
from pydantic import BaseModel, Field


class ClassCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    grade: str = Field(default="", max_length=50)


class ClassOut(BaseModel):
    id: int
    name: str
    grade: str
    student_count: int = 0
    created_at: str


class StudentCreate(BaseModel):
    student_no: str = Field(default="", max_length=50)
    name: str = Field(..., min_length=1, max_length=50)


class StudentUpdate(BaseModel):
    student_no: str | None = None
    name: str | None = None


class StudentBulkTextImport(BaseModel):
    text: str = Field(..., min_length=1)


class StudentOut(BaseModel):
    id: int
    class_id: int
    student_no: str
    name: str
    created_at: str


class BubbleBlock(BaseModel):
    id: str
    x: float = Field(..., ge=0.0, le=1.0)
    y: float = Field(..., ge=0.0, le=1.0)
    w: float = Field(..., gt=0.0, le=1.0)
    h: float = Field(..., gt=0.0, le=1.0)
    start_q: int = Field(..., ge=1)
    question_count: int = Field(..., ge=1, le=200)
    option_count: int = Field(default=4, ge=2, le=8)
    direction: Literal["horizontal", "vertical"] = "horizontal"
    cell_padding: float = Field(default=0.14, ge=0.0, le=0.4)


class NameRegion(BaseModel):
    id: str
    label: str = "姓名/学号"
    x: float = Field(..., ge=0.0, le=1.0)
    y: float = Field(..., ge=0.0, le=1.0)
    w: float = Field(..., gt=0.0, le=1.0)
    h: float = Field(..., gt=0.0, le=1.0)


class IdBubbleBlock(BaseModel):
    id: str
    label: str = "考号/学号涂卡区"
    x: float = Field(..., ge=0.0, le=1.0)
    y: float = Field(..., ge=0.0, le=1.0)
    w: float = Field(..., gt=0.0, le=1.0)
    h: float = Field(..., gt=0.0, le=1.0)
    digits: int = Field(default=4, ge=1, le=16)
    direction: Literal["vertical", "horizontal"] = "vertical"
    zero_first: bool = True
    cell_padding: float = Field(default=0.14, ge=0.0, le=0.4)


class SubjectiveRegion(BaseModel):
    id: str
    question_no: int = Field(..., ge=1)
    question_label: str = Field(default="", max_length=50)
    question_type: Literal["blank", "subjective"] = "subjective"
    x: float = Field(..., ge=0.0, le=1.0)
    y: float = Field(..., ge=0.0, le=1.0)
    w: float = Field(..., gt=0.0, le=1.0)
    h: float = Field(..., gt=0.0, le=1.0)
    max_score: float = Field(default=4.0, ge=0.0)
    answer: str = Field(default="", max_length=2000)
    rubric: str = Field(default="", max_length=1000)


class AnswerKeyItem(BaseModel):
    question_no: int = Field(..., ge=1)
    question_label: str = Field(default="", max_length=50)
    question_type: Literal["choice", "blank", "subjective"] = "choice"
    answer: str = Field(default="", max_length=2000)
    score: float = Field(default=2.0, ge=0.0)
    rubric: str = Field(default="", max_length=1000)


class ExamCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    subject: str = Field(default="", max_length=100)
    exam_mode: Literal["omr", "homework_ai"] = "omr"


class ExamUpdate(BaseModel):
    title: str | None = None
    subject: str | None = None
    exam_mode: Literal["omr", "homework_ai"] | None = None
    blocks: list[BubbleBlock] | None = None
    id_blocks: list[IdBubbleBlock] | None = None
    name_regions: list[NameRegion] | None = None
    subjective_regions: list[SubjectiveRegion] | None = None
    answer_key: list[AnswerKeyItem] | None = None


class ExamOut(BaseModel):
    id: int
    title: str
    subject: str
    exam_mode: Literal["omr", "homework_ai"] = "omr"
    blank_image_url: str
    image_width: int
    image_height: int
    blocks: list[BubbleBlock]
    id_blocks: list[IdBubbleBlock] = Field(default_factory=list)
    name_regions: list[NameRegion]
    subjective_regions: list[SubjectiveRegion] = Field(default_factory=list)
    answer_key: list[AnswerKeyItem]
    total_score: float
    created_at: str
    updated_at: str


class SessionCreate(BaseModel):
    exam_id: int
    class_id: int
    title: str | None = None
    ai_mode: str = "inherit"


class SessionOut(BaseModel):
    id: int
    exam_id: int
    exam_title: str
    class_id: int
    class_name: str
    title: str
    ai_mode: str
    submission_count: int = 0
    needs_review_count: int = 0
    avg_score: float = 0.0
    created_at: str


class AnswerResultItem(BaseModel):
    question_no: int
    question_label: str = ""
    question_type: str = "choice"  # choice, blank, subjective
    standard_answer: str
    max_score: float
    cv_choice: str = ""
    ai_choice: str = ""
    selected: str = ""
    is_correct: bool = False
    earned_score: float = 0.0
    confidence: float = 0.0
    status: str = "ok"  # ok, blank, faint, multi, ambiguous, ai_conflict, manual, partial
    needs_review: bool = False
    verified_by: str = "cv"  # cv, ai_arbitrated, dual_agree, manual, ai_homework
    ai_comment: str = ""
    bbox: list[float] = Field(default_factory=list)
    option_scores: dict[str, float] = Field(default_factory=dict)


class NameCandidate(BaseModel):
    student_id: int
    student_no: str
    name: str
    confidence: float


class SubmissionOut(BaseModel):
    id: int
    session_id: int
    student_id: int | None
    student_name: str = ""
    student_no: str = ""
    student_match_confidence: float
    ocr_raw_text: str
    name_candidates: list[NameCandidate]
    name_needs_review: bool
    raw_image_url: str
    aligned_image_url: str
    annotated_image_url: str
    name_crop_url: str
    alignment_status: str
    score: float
    max_score: float
    correct_count: int
    total_questions: int
    answers: list[AnswerResultItem]
    needs_review_count: int
    status: str
    warning_message: str
    created_at: str
    updated_at: str


class SubmissionOverrideRequest(BaseModel):
    student_id: int | None = None
    confirm_name: bool = False
    answers: dict[int, str] | None = None  # {question_no: "A" | "B" | "" | text ...}
    score_overrides: dict[int, float] | None = None
    comment_overrides: dict[int, str] | None = None
    bbox_overrides: dict[int, list[float]] | None = None
    confirm_all_questions: bool = False


class SettingsPayload(BaseModel):
    ai_provider: Literal["disabled", "gemini", "openai_compatible"] = "disabled"
    ai_mode: Literal["smart", "full_cross_check"] = "smart"
    ai_api_key: str = ""
    ai_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    ai_model: str = "gemini-3.5-flash-lite"
    omr_fill_threshold: float = Field(default=0.22, ge=0.05, le=0.7)
    omr_low_threshold: float = Field(default=0.11, ge=0.02, le=0.5)
    omr_margin_threshold: float = Field(default=0.09, ge=0.01, le=0.5)
    homework_refine_bbox: bool = True


class TestAiResponse(BaseModel):
    ok: bool
    provider: str
    model: str
    latency_ms: int
    message: str
    raw_reply: str = ""


class AnalyticsQuestionStat(BaseModel):
    question_no: int
    standard_answer: str
    max_score: float
    answered_count: int
    correct_count: int
    accuracy: float
    option_counts: dict[str, int]
    option_ratios: dict[str, float]


class SessionAnalyticsOut(BaseModel):
    session_id: int
    total_students: int
    submitted_count: int
    matched_student_count: int
    needs_review_submissions: int
    avg_score: float
    max_score_achieved: float
    min_score_achieved: float
    exam_total_score: float
    pass_rate: float
    missing_students: list[dict[str, Any]]
    score_buckets: list[dict[str, Any]]
    question_stats: list[AnalyticsQuestionStat]
    hardest_questions: list[AnalyticsQuestionStat]
