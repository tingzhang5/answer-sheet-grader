export interface ClassItem {
  id: number;
  name: string;
  grade: string;
  student_count: number;
  created_at: string;
}

export interface StudentItem {
  id: number;
  class_id: number;
  student_no: string;
  name: string;
  created_at: string;
}

export interface BubbleBlock {
  id: string;
  x: number;
  y: number;
  w: number;
  h: number;
  start_q: number;
  question_count: number;
  option_count: number;
  direction: 'horizontal' | 'vertical';
  cell_padding: number;
}

export interface NameRegion {
  id: string;
  label: string;
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface IdBubbleBlock {
  id: string;
  label: string;
  x: number;
  y: number;
  w: number;
  h: number;
  digits: number;
  direction: 'vertical' | 'horizontal';
  zero_first: boolean;
  cell_padding: number;
}

export interface SubjectiveRegion {
  id: string;
  question_no: number;
  question_label: string;
  question_type: 'blank' | 'subjective';
  x: number;
  y: number;
  w: number;
  h: number;
  max_score: number;
  answer: string;
  rubric: string;
}

export interface DesignerChoiceGroup {
  start_q: number;
  question_count: number;
  option_count: number;
  score_per_q: number;
}

export interface DesignerSubjectiveItem {
  question_no: number;
  question_label: string;
  question_type: 'blank' | 'subjective';
  max_score: number;
  lines: number;
  box_height: number;
  prompt_hint: string;
}

export interface SheetDesignerConfig {
  title: string;
  subtitle: string;
  subject: string;
  theme: 'red' | 'bw';
  bubble_shape: 'circle' | 'rect';
  show_fiducials: boolean;
  header_fields: string[];
  id_digits: number;
  id_title: string;
  choice_section_title: string;
  choice_groups: DesignerChoiceGroup[];
  subjective_section_title: string;
  subjective_items: DesignerSubjectiveItem[];
}

export interface AnswerKeyItem {
  question_no: number;
  question_label?: string;
  question_type?: 'choice' | 'blank' | 'subjective';
  answer: string;
  score: number;
  rubric?: string;
}

export interface ExamItem {
  id: number;
  title: string;
  subject: string;
  exam_mode: 'omr' | 'homework_ai';
  blank_image_url: string;
  image_width: number;
  image_height: number;
  blocks: BubbleBlock[];
  id_blocks: IdBubbleBlock[];
  name_regions: NameRegion[];
  subjective_regions: SubjectiveRegion[];
  answer_key: AnswerKeyItem[];
  total_score: number;
  created_at: string;
  updated_at: string;
}

export interface SessionItem {
  id: number;
  exam_id: number;
  exam_title: string;
  class_id: number;
  class_name: string;
  title: string;
  ai_mode: string;
  submission_count: number;
  needs_review_count: number;
  avg_score: number;
  created_at: string;
}

export interface AnswerResultItem {
  question_no: number;
  question_label?: string;
  question_type?: 'choice' | 'blank' | 'subjective' | string;
  standard_answer: string;
  max_score: number;
  cv_choice: string;
  ai_choice: string;
  selected: string;
  is_correct: boolean;
  earned_score: number;
  confidence: number;
  status: string;
  needs_review: boolean;
  verified_by: string;
  ai_comment?: string;
  bbox?: number[];
  option_scores: Record<string, number>;
}

export interface NameCandidate {
  student_id: number;
  student_no: string;
  name: string;
  confidence: number;
}

export interface SubmissionItem {
  id: number;
  session_id: number;
  student_id: number | null;
  student_name: string;
  student_no: string;
  student_match_confidence: number;
  ocr_raw_text: string;
  name_candidates: NameCandidate[];
  name_needs_review: boolean;
  raw_image_url: string;
  aligned_image_url: string;
  annotated_image_url: string;
  name_crop_url: string;
  alignment_status: string;
  score: number;
  max_score: number;
  correct_count: number;
  total_questions: number;
  answers: AnswerResultItem[];
  needs_review_count: number;
  status: string;
  warning_message: string;
  created_at: string;
  updated_at: string;
}

export interface SessionDetailResponse {
  session: {
    id: number;
    exam_id: number;
    exam_title: string;
    exam_subject: string;
    exam_mode?: 'omr' | 'homework_ai';
    total_score: number;
    class_id: number;
    class_name: string;
    title: string;
    ai_mode: string;
    created_at: string;
  };
  roster: Array<{ id: number; student_no: string; name: string }>;
  submissions: SubmissionItem[];
}

export interface SessionAnalytics {
  session_id: number;
  total_students: number;
  submitted_count: number;
  matched_student_count: number;
  needs_review_submissions: number;
  avg_score: number;
  max_score_achieved: number;
  min_score_achieved: number;
  exam_total_score: number;
  pass_rate: number;
  missing_students: Array<{ id: number; student_no: string; name: string }>;
  score_buckets: Array<{ label: string; count: number }>;
  question_stats: Array<{
    question_no: number;
    standard_answer: string;
    max_score: number;
    answered_count: number;
    correct_count: number;
    accuracy: number;
    option_counts: Record<string, number>;
    option_ratios: Record<string, number>;
  }>;
  hardest_questions: Array<{
    question_no: number;
    standard_answer: string;
    max_score: number;
    answered_count: number;
    correct_count: number;
    accuracy: number;
    option_counts: Record<string, number>;
    option_ratios: Record<string, number>;
  }>;
}

export interface SettingsPayload {
  ai_provider: 'disabled' | 'gemini' | 'openai_compatible';
  ai_mode: 'smart' | 'full_cross_check';
  ai_api_key: string;
  ai_base_url: string;
  ai_model: string;
  omr_fill_threshold: number;
  omr_low_threshold: number;
  omr_margin_threshold: number;
  homework_refine_bbox: boolean;
}

export interface TestAiResponse {
  ok: boolean;
  provider: string;
  model: string;
  latency_ms: number;
  message: string;
  raw_reply: string;
}
