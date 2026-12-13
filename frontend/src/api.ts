import type {
  AnswerKeyItem,
  BubbleBlock,
  ClassItem,
  ExamItem,
  IdBubbleBlock,
  NameRegion,
  SessionAnalytics,
  SessionDetailResponse,
  SessionItem,
  SettingsPayload,
  SheetDesignerConfig,
  StudentItem,
  SubjectiveRegion,
  SubmissionItem,
  TestAiResponse,
} from './types'

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, init)
  if (!resp.ok) {
    let msg = `请求失败 (${resp.status})`
    try {
      const data = await resp.json()
      if (data?.detail) msg = String(data.detail)
    } catch {
      // ignore parse failure
    }
    throw new Error(msg)
  }
  return (await resp.json()) as T
}

export const api = {
  // Classes & Students
  listClasses: () => request<ClassItem[]>('/api/classes'),
  createClass: (name: string, grade = '') =>
    request<ClassItem>('/api/classes', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, grade }),
    }),
  updateClass: (id: number, name: string, grade = '') =>
    request<ClassItem>(`/api/classes/${id}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, grade }),
    }),
  deleteClass: (id: number) => request<{ ok: boolean }>(`/api/classes/${id}`, { method: 'DELETE' }),
  listStudents: (classId: number) => request<StudentItem[]>(`/api/classes/${classId}/students`),
  addStudent: (classId: number, student_no: string, name: string) =>
    request<StudentItem>(`/api/classes/${classId}/students`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ student_no, name }),
    }),
  updateStudent: (studentId: number, student_no: string, name: string) =>
    request<StudentItem>(`/api/students/${studentId}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ student_no, name }),
    }),
  deleteStudent: (studentId: number) =>
    request<{ ok: boolean }>(`/api/students/${studentId}`, { method: 'DELETE' }),
  importStudentsText: (classId: number, text: string) =>
    request<{ imported: number }>(`/api/classes/${classId}/students/import-text`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
    }),
  importStudentsFile: (classId: number, file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return request<{ imported: number }>(`/api/classes/${classId}/students/import-file`, {
      method: 'POST',
      body: fd,
    })
  },

  // Exams
  listExams: () => request<ExamItem[]>('/api/exams'),
  getExam: (id: number) => request<ExamItem>(`/api/exams/${id}`),
  createExam: (title: string, subject = '', exam_mode: 'omr' | 'homework_ai' = 'omr') =>
    request<ExamItem>('/api/exams', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title, subject, exam_mode }),
    }),
  uploadBlankSheet: (examId: number, file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return request<ExamItem>(`/api/exams/${examId}/blank`, { method: 'POST', body: fd })
  },
  extractAnswerKey: (examId: number, file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return request<{ questions: AnswerKeyItem[] }>(`/api/exams/${examId}/extract-answer-key`, {
      method: 'POST',
      body: fd,
    })
  },
  autoDetectLayout: (examId: number, file?: File) => {
    const fd = new FormData()
    if (file) fd.append('file', file)
    return request<{
      method: string
      title_guess: string
      subject_guess: string
      blocks: BubbleBlock[]
      id_blocks: IdBubbleBlock[]
      name_regions: NameRegion[]
      subjective_regions: SubjectiveRegion[]
      answer_key: AnswerKeyItem[]
      message: string
    }>(`/api/exams/${examId}/auto-detect-layout`, {
      method: 'POST',
      body: file ? fd : undefined,
    })
  },
  parseSheetDesign: (file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return request<{ config: SheetDesignerConfig; message: string }>('/api/exams/parse-sheet-design', {
      method: 'POST',
      body: fd,
    })
  },
  previewExamDetect: (
    examId: number,
    payload: { blocks?: BubbleBlock[]; id_blocks?: IdBubbleBlock[]; answer_key?: AnswerKeyItem[] },
  ) =>
    request<{
      answers: Array<{ question_no: number; selected: string; standard_answer: string; status: string; is_correct: boolean }>
      id_read_result: { student_no: string; confidence: number; needs_review: boolean }
      preview_image_data_url: string
    }>(`/api/exams/${examId}/preview-detect`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  updateExam: (id: number, data: Partial<ExamItem>) =>
    request<ExamItem>(`/api/exams/${id}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    }),
  deleteExam: (id: number) => request<{ ok: boolean }>(`/api/exams/${id}`, { method: 'DELETE' }),

  // Sessions & Submissions
  listSessions: () => request<SessionItem[]>('/api/sessions'),
  createSession: (exam_id: number, class_id: number, title?: string, ai_mode = 'inherit') =>
    request<SessionItem>('/api/sessions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ exam_id, class_id, title, ai_mode }),
    }),
  getSessionDetail: (id: number) => request<SessionDetailResponse>(`/api/sessions/${id}`),
  deleteSession: (id: number) => request<{ ok: boolean }>(`/api/sessions/${id}`, { method: 'DELETE' }),
  getSessionQr: (id: number) =>
    request<{ url: string; lan_ip: string; port: number; qr_data_uri: string }>(`/api/sessions/${id}/qr`),
  uploadSubmissions: (sessionId: number, files: File[]) => {
    const fd = new FormData()
    files.forEach((f) => fd.append('files', f))
    return request<{ count: number; submissions: SubmissionItem[]; errors: string[] }>(
      `/api/sessions/${sessionId}/upload`,
      { method: 'POST', body: fd },
    )
  },
  reverifySessionAi: (sessionId: number, mode = 'full_cross_check') =>
    request<{ count: number; submissions: SubmissionItem[] }>(
      `/api/sessions/${sessionId}/reverify-ai?mode=${encodeURIComponent(mode)}`,
      { method: 'POST' },
    ),
  getSessionAnalytics: (sessionId: number) => request<SessionAnalytics>(`/api/sessions/${sessionId}/analytics`),
  overrideSubmission: (
    submissionId: number,
    payload: {
      student_id?: number | null
      confirm_name?: boolean
      answers?: Record<number, string>
      score_overrides?: Record<number, number>
      comment_overrides?: Record<number, string>
      bbox_overrides?: Record<number, number[]>
      confirm_all_questions?: boolean
    },
  ) =>
    request<SubmissionItem>(`/api/submissions/${submissionId}/override`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  reverifySingleAi: (submissionId: number, mode = 'full_cross_check') =>
    request<SubmissionItem>(`/api/submissions/${submissionId}/reverify-ai?mode=${encodeURIComponent(mode)}`, {
      method: 'POST',
    }),
  deleteSubmission: (submissionId: number) =>
    request<{ ok: boolean }>(`/api/submissions/${submissionId}`, { method: 'DELETE' }),

  // Settings
  getSettings: () => request<SettingsPayload>('/api/settings'),
  updateSettings: (payload: SettingsPayload) =>
    request<SettingsPayload>('/api/settings', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  testAiConnection: (payload: SettingsPayload) =>
    request<TestAiResponse>('/api/settings/test-ai', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
}

export async function compressImageFile(file: File, maxSide = 2000, quality = 0.88): Promise<File> {
  if (!file.type.startsWith('image/')) return file
  return new Promise((resolve) => {
    const img = new Image()
    const url = URL.createObjectURL(file)
    img.onload = () => {
      URL.revokeObjectURL(url)
      const longest = Math.max(img.width, img.height)
      if (longest <= maxSide && file.size < 1.5 * 1024 * 1024) {
        resolve(file)
        return
      }
      const scale = Math.min(1, maxSide / longest)
      const w = Math.max(1, Math.round(img.width * scale))
      const h = Math.max(1, Math.round(img.height * scale))
      const canvas = document.createElement('canvas')
      canvas.width = w
      canvas.height = h
      const ctx = canvas.getContext('2d')
      if (!ctx) {
        resolve(file)
        return
      }
      ctx.drawImage(img, 0, 0, w, h)
      canvas.toBlob(
        (blob) => {
          if (!blob) {
            resolve(file)
            return
          }
          resolve(new File([blob], file.name.replace(/\.[^.]+$/, '') + '.jpg', { type: 'image/jpeg' }))
        },
        'image/jpeg',
        quality,
      )
    }
    img.onerror = () => {
      URL.revokeObjectURL(url)
      resolve(file)
    }
    img.src = url
  })
}
