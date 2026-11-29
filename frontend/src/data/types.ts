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
  /** 交接/回收类动作需要随动作带上表单值 */
  actionForms?: Record<string, string[]>
  /** 行内可查看的关联卡片，例如救护档案的放归交接卡 */
  card?: { label: string; path: (row: EntryRow) => string }
}

export type RecallReceipt = {
  id?: string | null
  deviceNo?: string
  status?: string
  completed: boolean
  open?: boolean
  canComplete: boolean
  blockedBy?: string | null
  expectedAt?: string | null
  reason?: string
} | null

export type HandoverReceipt = {
  rescueNo: string
  cardNo: string
  cardStatus: string
  device: string
  individual: string
  outcome: string
  completed: boolean
  canTakeDevice: boolean
  wearRegistered: boolean
  effectiveWear: { rescueNo?: string; individual?: string; source?: string; at?: string } | null
  recall: RecallReceipt
  nextStep: string
  message: string
}

export type HandoverCard = {
  cardNo: string
  rescueNo: string
  rescueId: number
  rescueDate: string
  measures: string
  individual: string
  device: string
  handler: string
  status: string
  receipt: HandoverReceipt
  message: string
  carded: boolean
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
  entry?: EntryRow | null
  receipt?: Record<string, unknown> | null
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
