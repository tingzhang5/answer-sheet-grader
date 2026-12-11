import type { SubmissionItem } from '../types'

export interface RosterStudent {
  id: number
  student_no: string
  name: string
}

export interface DuplicateSubmissionGroup {
  student_id: number
  student_no: string
  name: string
  subIds: number[]
}

export interface SubmissionDuplicateInfo {
  isDupName: boolean
  sameNamePeers: RosterStudent[]
  isDupSubmission: boolean
  dupSubIds: number[]
  otherAssignedIds: Set<number>
}

export function getDuplicateNameMap(roster: RosterStudent[]): Map<string, RosterStudent[]> {
  const byName = new Map<string, RosterStudent[]>()
  for (const stu of roster) {
    const nm = (stu.name || '').trim()
    if (!nm) continue
    const list = byName.get(nm) || []
    list.push(stu)
    byName.set(nm, list)
  }
  const dupMap = new Map<string, RosterStudent[]>()
  for (const [nm, list] of byName.entries()) {
    if (list.length > 1) {
      dupMap.set(nm, list)
    }
  }
  return dupMap
}

export function getStudentSubmissionMap(submissions: SubmissionItem[]): Map<number, number[]> {
  const map = new Map<number, number[]>()
  for (const sub of submissions) {
    if (sub.student_id === null || sub.student_id === undefined) continue
    const list = map.get(sub.student_id) || []
    list.push(sub.id)
    map.set(sub.student_id, list)
  }
  return map
}

export function getDuplicateSubmissionGroups(
  roster: RosterStudent[],
  submissions: SubmissionItem[],
): DuplicateSubmissionGroup[] {
  const rosterById = new Map(roster.map((s) => [s.id, s]))
  const subMap = getStudentSubmissionMap(submissions)
  const groups: DuplicateSubmissionGroup[] = []
  for (const [sid, subIds] of subMap.entries()) {
    if (subIds.length <= 1) continue
    const stu = rosterById.get(sid)
    const fallbackSub = submissions.find((s) => s.student_id === sid)
    groups.push({
      student_id: sid,
      student_no: stu?.student_no ?? fallbackSub?.student_no ?? '',
      name: stu?.name ?? fallbackSub?.student_name ?? `#${sid}`,
      subIds,
    })
  }
  return groups
}

export function getSubmissionDuplicateInfo(
  sub: SubmissionItem,
  roster: RosterStudent[],
  submissions: SubmissionItem[],
  dupNameMap?: Map<string, RosterStudent[]>,
  subMap?: Map<number, number[]>,
): SubmissionDuplicateInfo {
  const dMap = dupNameMap || getDuplicateNameMap(roster)
  const sMap = subMap || getStudentSubmissionMap(submissions)

  const sameNamePeersMap = new Map<number, RosterStudent>()
  const primaryName = (sub.student_name || '').trim()
  if (primaryName && dMap.has(primaryName)) {
    for (const p of dMap.get(primaryName)!) {
      sameNamePeersMap.set(p.id, p)
    }
  }
  if (sameNamePeersMap.size === 0) {
    for (const cand of sub.name_candidates || []) {
      const cName = (cand.name || '').trim()
      if (cName && dMap.has(cName)) {
        for (const p of dMap.get(cName)!) {
          sameNamePeersMap.set(p.id, p)
        }
        break
      }
    }
  }
  const sameNamePeers = Array.from(sameNamePeersMap.values())
  const isDupName = sameNamePeers.length > 1

  const dupSubIds = sub.student_id !== null ? sMap.get(sub.student_id) || [] : []
  const isDupSubmission = dupSubIds.length > 1

  const otherAssignedIds = new Set<number>()
  for (const other of submissions) {
    if (other.id !== sub.id && other.student_id !== null && other.student_id !== undefined) {
      otherAssignedIds.add(other.student_id)
    }
  }

  return {
    isDupName,
    sameNamePeers,
    isDupSubmission,
    dupSubIds,
    otherAssignedIds,
  }
}
