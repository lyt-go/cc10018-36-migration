import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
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
  stationCode?: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action, station_code: stationCode ?? null }),
  })
  return await response.json()
}

export type WarningZone = {
  code: string
  name: string
  sea: string
  aliases: string[]
  station_codes: string[]
}

export async function listWarningZones(): Promise<{ items: WarningZone[]; total: number }> {
  const response = await request('/api/warning-zones')
  if (!response.ok) throw new Error('预警区划读取失败')
  return await response.json()
}

export async function zoneDetail(code: string): Promise<Record<string, unknown>> {
  const response = await request(`/api/warning-zones/${encodeURIComponent(code)}`)
  if (!response.ok) throw new Error('区划详情读取失败')
  return await response.json()
}

export async function stationDutyScope(stationCode: string): Promise<Record<string, unknown>> {
  const response = await request(`/api/warning-zones/by-station/${encodeURIComponent(stationCode)}`)
  if (!response.ok) throw new Error('值班范围读取失败')
  return await response.json()
}

export async function runRedTideMigration(): Promise<Record<string, unknown>> {
  const response = await request('/api/red-tide/migrate', { method: 'POST' })
  if (!response.ok) throw new Error('存量迁移执行失败')
  return await response.json()
}

export async function confirmAttribution(id: number, zoneCode: string): Promise<ActionResult> {
  const response = await request(`/api/red-tide/${id}/attribution`, {
    method: 'POST',
    body: JSON.stringify({ zone_code: zoneCode }),
  })
  return await response.json()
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
