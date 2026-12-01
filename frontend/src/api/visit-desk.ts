/** 到访办理台的请求封装：按片区看预约、签放许可、同步社区接应。 */
import { request } from './client'

export type DeskQuota = {
  district: string
  片区: string
  date: string
  日期: string
  slot: string
  时段: string
  capacity: number
  容量: number
  used: number
  已用名额: number
  remaining: number
  剩余名额: number
}

export type DeskApplication = {
  id: number
  编号: string
  类型: string
  预约id: number
  预约编号: string
  目标片区: string
  访客IDs: number[]
  访客: string[]
  状态: string
  占位: boolean
  说明: string
  许可编号?: string
}

export type DeskReservation = {
  id: number
  编号: string
  团队名称: string
  片区: string
  片区名称: string
  日期: string
  时段: string
  预约人数: number
  状态: string
  签到人数: number
  未到访人数: number
  已离场人数: number
  待转区人数: number
  待入区人数: number
  已入区人数: number
  待处理许可: number
  pending_applications: DeskApplication[]
  quota: DeskQuota
}

export type DeskDistrict = {
  key: string
  district: string
  片区: string
  status: string
  状态: string
  open: boolean
  开放: boolean
  quota: DeskQuota
  reservations: DeskReservation[]
  预约列表: DeskReservation[]
  签到人数: number
  待处理许可: number
}

export type DeskBoard = {
  date: string
  slot: string
  districts: DeskDistrict[]
  片区列表: DeskDistrict[]
  totals: {
    签到人数: number
    待处理许可: number
    待接应: number
  }
}

export type DeskVisitor = {
  id: number
  姓名: string
  角色: string
  陪同人: string
  预约编号: string
  状态: string
  位置: string
  入区片区: string
  最终去向: string
  身份已核: boolean
  签到时间: string | null
  离场时间: string | null
  占名额: boolean
}

export type DeskDetail = {
  reservation: DeskReservation
  预约: DeskReservation
  district: { key: string; 名称: string; 状态: string; 容量: number }
  片区: { key: string; 名称: string; 状态: string; 容量: number }
  visitors: DeskVisitor[]
  访客: DeskVisitor[]
  applications: DeskApplication[]
  申请: DeskApplication[]
  permits: DeskPermit[]
  许可: DeskPermit[]
  receipts: DeskReceipt[]
  接应清单: DeskReceipt[]
  quota: DeskQuota
  签到记录: { 访客id: number; 姓名: string; 角色: string; 签到时间: string | null; 状态: string }[]
  签到人数: number
  待处理许可: number
  最终去向: { 访客id: number; 姓名: string; 状态: string; 位置: string; 最终去向: string; 入区片区: string }[]
}

export type DeskReceipt = {
  id: number
  编号: string
  片区: string
  位置: string
  预约编号: string
  访客: string[]
  访客IDs: number[]
  类型: string
  签放结果: string
  接应状态: string
  许可编号: string
  接应人: string
  接应时间?: string
}

export type DeskPermit = {
  id: number
  编号: string
  片区: string
  日期: string
  时段: string
  访客IDs: number[]
  访客: string[]
  名额数: number
  状态: string
  签发时间: string
  签发人: string
}

async function read<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await request(path, init)
  if (!response.ok) throw new Error(`接口返回 ${response.status}，到访数据未更新`)
  return (await response.json()) as T
}

export function loadDeskBoard(): Promise<{ ok: boolean } & DeskBoard> {
  return read('/api/visit-desk/board')
}

export function loadReservation(key: string | number): Promise<{ ok: boolean } & DeskDetail> {
  return read(`/api/visit-desk/reservations/${key}`)
}

export function checkin(
  key: string | number,
  visitorIds: number[],
  operator = '接待员',
): Promise<{ ok: boolean; message: string; visitors: DeskVisitor[] }> {
  return read(`/api/visit-desk/reservations/${key}/checkin`, {
    method: 'POST',
    body: JSON.stringify({ visitor_ids: visitorIds, operator }),
  })
}

export function transferReservation(
  key: string | number,
  targetDistrict: string,
  visitorIds: number[],
  operator = '接待员',
): Promise<{ ok: boolean; message: string; application: DeskApplication | null }> {
  return read(`/api/visit-desk/reservations/${key}/transfer`, {
    method: 'POST',
    body: JSON.stringify({
      target_district: targetDistrict,
      visitor_ids: visitorIds,
      operator,
    }),
  })
}

export type ReleaseResult = {
  ok: boolean
  message: string
  application?: DeskApplication
  permit?: DeskPermit
  already_registered?: boolean
  reason?: string
  remaining?: number
  required?: number
}

export function releaseApplication(
  applicationId: number,
  operator = '接待员',
): Promise<ReleaseResult> {
  return read(`/api/visit-desk/applications/${applicationId}/release`, {
    method: 'POST',
    body: JSON.stringify({ operator }),
  })
}

export type RoundResult = {
  ok: boolean
  message: string
  released: { 编号: string; ok: boolean; message: string }[]
  waiting: { 编号: string; ok: boolean; message: string }[]
}

export function releaseRound(
  applicationIds: number[] = [],
  prefer = '',
  operator = '接待员',
): Promise<RoundResult> {
  return read('/api/visit-desk/release-round', {
    method: 'POST',
    body: JSON.stringify({
      application_ids: applicationIds,
      prefer: prefer || null,
      operator,
    }),
  })
}

export function retryPending(operator = '接待员'): Promise<RoundResult> {
  return read('/api/visit-desk/retry-pending', {
    method: 'POST',
    body: JSON.stringify({ operator }),
  })
}

export function adjustCapacity(
  district: string,
  delta: number,
  reason = '',
): Promise<{ ok: boolean; message: string; quota: DeskQuota }> {
  return read(`/api/visit-desk/districts/${district}/capacity`, {
    method: 'POST',
    body: JSON.stringify({ delta, reason }),
  })
}

export function closeDistrict(
  district: string,
  communityRecordId: number | null = null,
  reason = '社区共管完成执行',
): Promise<{ ok: boolean; message: string; snapshot: Record<string, unknown> }> {
  return read(`/api/visit-desk/districts/${district}/close`, {
    method: 'POST',
    body: JSON.stringify({ community_record_id: communityRecordId, reason }),
  })
}

export function loadReceipts(status = ''): Promise<{ ok: boolean; items: DeskReceipt[] }> {
  const query = status ? `?status=${encodeURIComponent(status)}` : ''
  return read(`/api/visit-desk/receipts${query}`)
}

export function acknowledgeReceipt(
  receiptId: number,
  attendant = '社区值守员',
): Promise<{ ok: boolean; message: string; receipt: DeskReceipt }> {
  return read(`/api/visit-desk/receipts/${receiptId}/acknowledge`, {
    method: 'POST',
    body: JSON.stringify({ attendant }),
  })
}

export type ReconcileDistrict = {
  district: string
  片区: string
  状态: string
  quota: DeskQuota
  已入区人数: number
  有效许可数: number
  balanced: boolean
}

export type ReconcileResult = {
  ok: boolean
  balanced: boolean
  message: string
  districts: ReconcileDistrict[]
  totals: Record<string, unknown>
}

export function loadReconcile(): Promise<ReconcileResult> {
  return read('/api/visit-desk/reconcile')
}

export function leaveVisitor(
  visitorId: number,
  operator = '接待员',
): Promise<{ ok: boolean; message: string; visitor: DeskVisitor }> {
  return read(`/api/visit-desk/visitors/${visitorId}/leave`, {
    method: 'POST',
    body: JSON.stringify({ operator }),
  })
}

export function resetDesk(): Promise<{ ok: boolean; message: string }> {
  return read('/api/visit-desk/reset', { method: 'POST' })
}
