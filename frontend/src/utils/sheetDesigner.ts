import type {
  AnswerKeyItem,
  BubbleBlock,
  IdBubbleBlock,
  NameRegion,
  SheetDesignerConfig,
  SubjectiveRegion,
} from '../types'

const OPTION_LETTERS = 'ABCDEFGH'

export const DESIGNER_PRESETS: Array<{ id: string; label: string; config: SheetDesignerConfig }> = [
  {
    id: 'hybrid_circle_id',
    label: '黑白圆圈机读卡 + 4位考号 + 非选择题（试卷同款）',
    config: {
      title: '学业质量检测答题卡',
      subtitle: '第Ⅰ卷（选择题）请用 2B 铅笔将对应圆圈涂黑涂实 · 第Ⅱ卷请用黑色签字笔作答',
      subject: '历史',
      theme: 'bw',
      bubble_shape: 'circle',
      show_fiducials: true,
      header_fields: ['班级', '姓名'],
      id_digits: 4,
      id_title: '考号填涂区',
      choice_section_title: '一、选择题',
      choice_groups: [
        { start_q: 1, question_count: 12, option_count: 4, score_per_q: 3 },
        { start_q: 13, question_count: 4, option_count: 4, score_per_q: 3 },
      ],
      subjective_section_title: '二、非选择题',
      subjective_items: [
        {
          question_no: 17,
          question_label: '17(1)',
          question_type: 'subjective',
          max_score: 14,
          lines: 4,
          box_height: 0,
          prompt_hint: '答：',
        },
        {
          question_no: 18,
          question_label: '17(2)',
          question_type: 'subjective',
          max_score: 2,
          lines: 0,
          box_height: 220,
          prompt_hint: '（作图 / 读图作答区）',
        },
      ],
    },
  },
  {
    id: 'standard_red_20',
    label: '标准 20 题红卡（抗蓝笔）',
    config: {
      title: '课堂随堂小测答题卡',
      subtitle: '请用 2B 铅笔或黑/蓝水笔将对应选项涂满涂实 · 勿折叠或污损四角定位黑块',
      subject: '',
      theme: 'red',
      bubble_shape: 'rect',
      show_fiducials: true,
      header_fields: ['姓名', '班级', '学号'],
      id_digits: 0,
      id_title: '考号填涂区',
      choice_section_title: '一、选择题',
      choice_groups: [
        { start_q: 1, question_count: 10, option_count: 4, score_per_q: 2 },
        { start_q: 11, question_count: 10, option_count: 4, score_per_q: 2 },
      ],
      subjective_section_title: '二、非选择题',
      subjective_items: [],
    },
  },
  {
    id: 'exam_40_6id',
    label: '40 题机读卡 + 6位考号',
    config: {
      title: '阶段检测答题卡',
      subtitle: '请先在右侧填写并填涂 6 位考号，再填涂选择题答案',
      subject: '',
      theme: 'bw',
      bubble_shape: 'circle',
      show_fiducials: true,
      header_fields: ['班级', '姓名'],
      id_digits: 6,
      id_title: '考号填涂区',
      choice_section_title: '一、选择题',
      choice_groups: [
        { start_q: 1, question_count: 15, option_count: 4, score_per_q: 2 },
        { start_q: 16, question_count: 15, option_count: 4, score_per_q: 2 },
        { start_q: 31, question_count: 10, option_count: 4, score_per_q: 2 },
      ],
      subjective_section_title: '二、非选择题',
      subjective_items: [],
    },
  },
]

export interface RenderedSheetResult {
  canvas: HTMLCanvasElement
  dataUrl: string
  width: number
  height: number
  blocks: BubbleBlock[]
  id_blocks: IdBubbleBlock[]
  name_regions: NameRegion[]
  subjective_regions: SubjectiveRegion[]
  answer_key: AnswerKeyItem[]
}

export function renderCustomAnswerSheet(cfg: SheetDesignerConfig): RenderedSheetResult {
  const groups = cfg.choice_groups?.length
    ? cfg.choice_groups
    : [{ start_q: 1, question_count: 10, option_count: 4, score_per_q: 2 }]
  const subjItems = cfg.subjective_items || []
  const idDigits = Math.max(0, Math.min(12, Number(cfg.id_digits) || 0))
  const isRed = cfg.theme === 'red'
  const isCircle = cfg.bubble_shape !== 'rect'
  const showFid = cfg.show_fiducials !== false

  const W = 1240
  const maxGroupRows = Math.max(...groups.map((g) => Math.max(1, Number(g.question_count) || 1)), 10)
  const choiceContentH = Math.max(idDigits > 0 ? 430 : 280, maxGroupRows * 38 + 70)
  const subjectiveNeedH = subjItems.reduce((acc, item) => {
    const linesH = (Number(item.lines) || 0) * 52
    const boxH = Number(item.box_height) || 0
    return acc + Math.max(84, linesH + boxH + 54) + 22
  }, 0)

  const headerEndY = 230
  const choiceStartY = headerEndY + 20
  const subjSectionGap = subjItems.length > 0 ? 74 : 40
  const totalContentH = choiceStartY + choiceContentH + subjSectionGap + subjectiveNeedH + 70
  const H = Math.max(1754, Math.ceil(totalContentH))

  const canvas = document.createElement('canvas')
  canvas.width = W
  canvas.height = H
  const ctx = canvas.getContext('2d')!

  ctx.fillStyle = '#ffffff'
  ctx.fillRect(0, 0, W, H)

  const ink = isRed ? '#dc2626' : '#1e293b'
  const softFill = isRed ? '#fef2f2' : '#f8fafc'
  const lineMuted = isRed ? '#fca5a5' : '#cbd5e1'
  const fontFam = '"PingFang SC", "Microsoft YaHei", sans-serif'

  if (showFid) {
    const fSize = 32
    const fPad = 38
    const fidCorners: Array<[number, number]> = [
      [fPad, fPad],
      [W - fPad - fSize, fPad],
      [W - fPad - fSize, H - fPad - fSize],
      [fPad, H - fPad - fSize],
    ]
    ctx.fillStyle = '#0f172a'
    for (const [fx, fy] of fidCorners) {
      ctx.fillRect(fx, fy, fSize, fSize)
    }
  }

  // Title & subtitle
  const titleTxt = (cfg.title || '自定义测验答题卡').trim()
  const subjTxt = (cfg.subject || '').trim()
  ctx.fillStyle = ink
  ctx.textAlign = 'center'
  ctx.font = `800 34px ${fontFam}`
  ctx.fillText(subjTxt ? `${titleTxt}（${subjTxt}）` : titleTxt, W / 2, 82)

  ctx.fillStyle = '#475569'
  ctx.font = `500 17px ${fontFam}`
  ctx.fillText(
    (cfg.subtitle || '请使用 2B 铅笔将对应选项涂黑涂实 · 请保持卡面整洁').trim(),
    W / 2,
    116,
  )
  ctx.textAlign = 'left'

  // Header fields box
  const nameBox = { x: 88, y: 138, w: W - 176, h: 74 }
  ctx.fillStyle = softFill
  ctx.strokeStyle = ink
  ctx.lineWidth = 2
  ctx.fillRect(nameBox.x, nameBox.y, nameBox.w, nameBox.h)
  ctx.strokeRect(nameBox.x, nameBox.y, nameBox.w, nameBox.h)

  const fields = cfg.header_fields?.length ? cfg.header_fields : ['班级', '姓名']
  const fieldColW = (nameBox.w - 40) / fields.length
  ctx.fillStyle = ink
  ctx.font = `700 20px ${fontFam}`
  fields.forEach((f, idx) => {
    const fx = nameBox.x + 24 + idx * fieldColW
    ctx.fillText(`${f}：_____________`, fx, nameBox.y + 45)
  })

  const nameRegions: NameRegion[] = [
    {
      id: 'des_name_1',
      label: fields.join('/'),
      x: Number((nameBox.x / W).toFixed(4)),
      y: Number((nameBox.y / H).toFixed(4)),
      w: Number((nameBox.w / W).toFixed(4)),
      h: Number((nameBox.h / H).toFixed(4)),
    },
  ]

  // Choice + Optional ID Card Outer Box
  const cardX = 88
  const cardY = choiceStartY + 34
  const cardW = W - 176
  const cardH = choiceContentH

  ctx.fillStyle = ink
  ctx.font = `700 22px ${fontFam}`
  const choiceTotalScore = groups.reduce(
    (s, g) => s + (Number(g.question_count) || 0) * (Number(g.score_per_q) || 0),
    0,
  )
  ctx.fillText(
    `${(cfg.choice_section_title || '一、选择题').trim()}（共 ${choiceTotalScore} 分）`,
    cardX,
    choiceStartY + 22,
  )

  ctx.strokeStyle = ink
  ctx.lineWidth = 2.4
  ctx.strokeRect(cardX, cardY, cardW, cardH)

  const idBlocks: IdBubbleBlock[] = []
  let choiceAreaW = cardW - 44

  if (idDigits > 0) {
    const idColW = Math.max(26, Math.min(44, Math.floor(290 / Math.max(idDigits, 4))))
    const idGridW = idDigits * idColW + 24
    const idOuterW = Math.max(idGridW + 20, 175)
    const idOuterX = cardX + cardW - idOuterW
    choiceAreaW = idOuterX - cardX - 24

    // Vertical divider
    ctx.strokeStyle = ink
    ctx.lineWidth = 2
    ctx.beginPath()
    ctx.moveTo(idOuterX, cardY)
    ctx.lineTo(idOuterX, cardY + cardH)
    ctx.stroke()

    const actualGridW = idDigits * idColW
    const gridX = idOuterX + (idOuterW - actualGridW) / 2
    const writeBoxY = cardY + 14
    const writeBoxH = 38

    ctx.font = `600 13px ${fontFam}`
    ctx.fillStyle = '#475569'
    ctx.textAlign = 'center'
    ctx.fillText((cfg.id_title || '考号填涂区').trim(), idOuterX + idOuterW / 2, writeBoxY - 2 + 12)

    // Top handwritten digit boxes
    const wbTop = writeBoxY + 18
    for (let d = 0; d < idDigits; d++) {
      const cx = gridX + d * idColW
      ctx.strokeStyle = ink
      ctx.lineWidth = 1.5
      ctx.strokeRect(cx + 2, wbTop, idColW - 4, writeBoxH)
    }

    // 0-9 bubble matrix
    const matY = wbTop + writeBoxH + 14
    const matH = Math.min(cardH - (matY - cardY) - 18, 340)
    const rowH = matH / 10
    ctx.lineWidth = 1.5
    ctx.strokeRect(gridX, matY, actualGridW, matH)

    for (let d = 0; d < idDigits; d++) {
      const cx = gridX + d * idColW
      for (let num = 0; num < 10; num++) {
        const cy = matY + num * rowH
        const centerX = cx + idColW / 2
        const centerY = cy + rowH / 2
        const radius = Math.max(7, Math.min(idColW, rowH) * 0.34)
        ctx.strokeStyle = ink
        ctx.lineWidth = 1.4
        if (isCircle) {
          ctx.beginPath()
          ctx.arc(centerX, centerY, radius, 0, Math.PI * 2)
          ctx.stroke()
        } else {
          ctx.strokeRect(centerX - radius, centerY - radius * 0.85, radius * 2, radius * 1.7)
        }
        ctx.fillStyle = ink
        ctx.font = `600 ${Math.max(10, Math.round(radius * 1.05))}px sans-serif`
        ctx.fillText(String(num), centerX, centerY + 4)
      }
    }
    ctx.textAlign = 'left'

    idBlocks.push({
      id: 'des_id_1',
      label: (cfg.id_title || '考号填涂区').trim(),
      x: Number((gridX / W).toFixed(4)),
      y: Number((matY / H).toFixed(4)),
      w: Number((actualGridW / W).toFixed(4)),
      h: Number((matH / H).toFixed(4)),
      digits: idDigits,
      direction: 'vertical',
      zero_first: true,
      cell_padding: 0.14,
    })
  }

  // Choice Columns inside card
  const numCols = groups.length
  const groupColGap = Math.max(20, Math.min(44, Math.floor(choiceAreaW * 0.04)))
  const singleGroupW = (choiceAreaW - groupColGap * (numCols - 1)) / numCols
  const blocks: BubbleBlock[] = []
  const answerKey: AnswerKeyItem[] = []
  const padQNo = 46

  groups.forEach((grp, idx) => {
    const startQ = Math.max(1, Number(grp.start_q) || 1)
    const qCnt = Math.max(1, Number(grp.question_count) || 5)
    const optCnt = Math.max(2, Math.min(8, Number(grp.option_count) || 4))
    const spq = Math.max(0, Number(grp.score_per_q) || 2)
    const letters = OPTION_LETTERS.slice(0, optCnt).split('')

    const gx = cardX + 22 + idx * (singleGroupW + groupColGap)
    const gy = cardY + 26
    const boxX = gx + padQNo
    const boxW = Math.max(60, Math.min(singleGroupW - padQNo - 6, optCnt * 46))
    const maxRowH = 38
    const boxH = Math.min(qCnt * maxRowH, cardH - 52)
    const cellW = boxW / optCnt
    const cellH = boxH / qCnt

    for (let r = 0; r < qCnt; r++) {
      const qNo = startQ + r
      const ry = gy + r * cellH

      if (r % 2 === 1) {
        ctx.fillStyle = softFill
        ctx.fillRect(gx + 4, ry, boxX - gx + boxW, cellH)
      }

      ctx.fillStyle = ink
      ctx.font = `700 15px sans-serif`
      ctx.textAlign = 'right'
      ctx.fillText(String(qNo), boxX - 10, ry + cellH / 2 + 5)

      ctx.textAlign = 'center'
      for (let o = 0; o < optCnt; o++) {
        const cx = boxX + (o + 0.5) * cellW
        const cy = ry + cellH / 2
        const rad = Math.max(7, Math.min(cellW, cellH) * 0.34)
        ctx.strokeStyle = ink
        ctx.lineWidth = 1.5
        if (isCircle) {
          ctx.beginPath()
          ctx.arc(cx, cy, rad, 0, Math.PI * 2)
          ctx.stroke()
        } else {
          ctx.strokeRect(cx - rad * 1.05, cy - rad * 0.85, rad * 2.1, rad * 1.7)
        }
        ctx.fillStyle = ink
        ctx.font = `600 ${Math.max(10, Math.round(rad * 1.05))}px sans-serif`
        ctx.fillText(letters[o], cx, cy + 4)
      }

      answerKey.push({
        question_no: qNo,
        question_label: String(qNo),
        question_type: 'choice',
        answer: letters[r % optCnt],
        score: spq,
        rubric: '',
      })
    }
    ctx.textAlign = 'left'

    blocks.push({
      id: `des_b_${idx + 1}`,
      x: Number((boxX / W).toFixed(4)),
      y: Number((gy / H).toFixed(4)),
      w: Number((boxW / W).toFixed(4)),
      h: Number((boxH / H).toFixed(4)),
      start_q: startQ,
      question_count: qCnt,
      option_count: optCnt,
      direction: 'horizontal',
      cell_padding: 0.14,
    })
  })

  // Subjective / Non-choice section
  const subjectiveRegions: SubjectiveRegion[] = []
  if (subjItems.length > 0) {
    let curY = cardY + cardH + 46
    const subjTotalScore = subjItems.reduce((s, item) => s + (Number(item.max_score) || 0), 0)
    ctx.fillStyle = ink
    ctx.font = `700 22px ${fontFam}`
    ctx.fillText(
      `${(cfg.subjective_section_title || '二、非选择题').trim()}（共 ${subjTotalScore} 分）`,
      cardX,
      curY,
    )
    curY += 18

    subjItems.forEach((item, idx) => {
      const qNo = Math.max(1, Number(item.question_no) || 17 + idx)
      const qLabel = (item.question_label || String(qNo)).trim()
      const maxSc = Math.max(0, Number(item.max_score) || 4)
      const lines = Math.max(0, Number(item.lines) || 0)
      const boxH = Math.max(0, Number(item.box_height) || 0)
      const promptHint = (item.prompt_hint || '').trim()

      const regionH = Math.max(82, lines * 52 + boxH + 46)
      const rx = cardX
      const ry = curY
      const rw = cardW

      ctx.strokeStyle = ink
      ctx.lineWidth = 1.6
      ctx.strokeRect(rx, ry, rw, regionH)

      ctx.fillStyle = ink
      ctx.font = `700 18px ${fontFam}`
      ctx.fillText(`${qLabel}（${maxSc}分）${promptHint ? '  ' + promptHint : ''}`, rx + 18, ry + 30)

      let lineY = ry + 66
      for (let l = 0; l < lines; l++) {
        ctx.strokeStyle = lineMuted
        ctx.lineWidth = 1.4
        ctx.beginPath()
        ctx.moveTo(rx + 24, lineY)
        ctx.lineTo(rx + rw - 24, lineY)
        ctx.stroke()
        lineY += 52
      }

      if (boxH > 0) {
        const innerY = lines > 0 ? lineY - 20 : ry + 46
        const innerH = Math.max(60, ry + regionH - innerY - 16)
        ctx.strokeStyle = lineMuted
        ctx.setLineDash([8, 5])
        ctx.lineWidth = 1.5
        ctx.strokeRect(rx + 24, innerY, rw - 48, innerH)
        ctx.setLineDash([])
      }

      subjectiveRegions.push({
        id: `des_subj_${idx + 1}`,
        question_no: qNo,
        question_label: qLabel,
        question_type: item.question_type === 'blank' ? 'blank' : 'subjective',
        x: Number((rx / W).toFixed(4)),
        y: Number((ry / H).toFixed(4)),
        w: Number((rw / W).toFixed(4)),
        h: Number((regionH / H).toFixed(4)),
        max_score: maxSc,
        answer: '',
        rubric: '',
      })

      answerKey.push({
        question_no: qNo,
        question_label: qLabel,
        question_type: item.question_type === 'blank' ? 'blank' : 'subjective',
        answer: '',
        score: maxSc,
        rubric: '',
      })

      curY += regionH + 20
    })
  }

  answerKey.sort((a, b) => a.question_no - b.question_no)

  return {
    canvas,
    dataUrl: canvas.toDataURL('image/png'),
    width: W,
    height: H,
    blocks,
    id_blocks: idBlocks,
    name_regions: nameRegions,
    subjective_regions: subjectiveRegions,
    answer_key: answerKey,
  }
}
