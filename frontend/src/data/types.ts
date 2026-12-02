/** 工作台的记录、分页结果与操作回执。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  hold?: { action: string; source: string; match_field: string; source_status: string; message: string } | null
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
  entry?: ContinuationSheet | null
}

export type ContinuationSegment = {
  seq: number
  name: string
  state: string
  outdoor_owner: string
  indoor_owner: string
  completed_venue: string | null
  completed_by: string | null
  completed_at: string | null
  present_people: string[]
  original_site_signed: boolean
  signed_by: string | null
  signed_at: string | null
  reconciled: boolean
  reconcile_note: string | null
  plan_note: string | null
}

export type ContinuationDispatch = {
  seq: number
  segment: string
  owner: string
  task: string
  state: string
  at: string
}

export type ContinuationSheet = {
  id: number
  status: string
  switch_key: string
  emergency_id: number | null
  emergency_plan: string
  contact: string
  rehearsal_date: string
  original_venue: string
  indoor_venue: string
  outdoor_lead: string
  indoor_lead: string
  director: string
  outdoor_closer: string
  present_people: string[]
  segments: ContinuationSegment[]
  dispatches: ContinuationDispatch[]
  reports: { at: string; by: string; note: string; duplicate: boolean }[]
  next_segment: ContinuationSegment | null
  next_indoor_segment: ContinuationSegment | null
  original_signoff: {
    closer: string
    signed: boolean
    can_sign: boolean
    unsigned_count: number
    unsigned_segments: string[]
    unsigned_seq: number[]
  }
  segment_summary: Record<string, number>
  can_close: boolean
  close_blockers: string[]
  active: boolean
  todo_pending: boolean
  report_count: number
  dispatched_count: number
  created_at: string
  closed_at: string | null
  closed_by: string | null
}

export type ContinuationPage = {
  items: ContinuationSheet[]
  total: number
  page: number
  size: number
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
