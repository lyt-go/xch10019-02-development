import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type {
  ActionResult,
  EntryRow,
  HandoverCard,
  HandoverReceipt,
  OverviewResult,
  PageResult,
} from '@/data/types'
import { fetchJson } from './client'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
  values: Record<string, string> = {},
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action, values }),
  })
  return await response.json()
}

/** 从救护档案查看放归交接卡（含回执）。 */
export async function loadHandoverCard(id: number): Promise<HandoverCard> {
  return fetchJson<HandoverCard>(`/api/rescue_record/${id}/handover`)
}

/** 救护员回读交接回执：能否带原设备出发、回收何时能办完。 */
export async function loadHandoverReceipt(id: number): Promise<HandoverReceipt> {
  return fetchJson<HandoverReceipt>(`/api/rescue_record/${id}/handover/receipt`)
}

export type DeviceReceipt = {
  deviceNo: string
  rescueNo: string
  cardNo: string
  status: string
  completed: boolean
  canComplete: boolean
  blockedBy: string | null
  expectedAt: string | null
}

/** 设备管理员按设备回读回收回执；可按救护档案编号核对。 */
export async function loadDeviceReceipt(id: number): Promise<DeviceReceipt> {
  return fetchJson<DeviceReceipt>(`/api/tracking_device/${id}/receipt`)
}

export function handoverCardPath(id: number): string {
  return `/api/rescue_record/${id}/handover`
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}
