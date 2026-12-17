import React from 'react'

export function PriorityBadge({ value }: { value: string }) {
  const cls =
    value === 'Critical'
      ? 'b-red'
      : value === 'High'
        ? 'b-amber'
        : value === 'Medium'
          ? 'b-blue'
          : value === 'Low' || value === 'Closed'
            ? 'b-green'
            : value === 'Checking'
              ? 'b-purple'
              : 'b-gray'
  return <span className={`badge ${cls}`}>{value}</span>
}

export function StatusStatementBadge({ value }: { value: string | null | undefined }) {
  if (!value) return <span className="muted">—</span>
  const cls =
    value === 'Delayed'
      ? 'b-red'
      : value === 'Risky'
        ? 'b-amber'
        : value === 'On Track'
          ? 'b-green'
          : value === 'Hold'
            ? 'b-purple'
            : 'b-gray'
  return <span className={`badge ${cls}`}>{value}</span>
}

export function StageBadge({ value }: { value: string }) {
  const cls =
    value === 'Closed' || value === 'Ready to close'
      ? 'b-green'
      : value === 'Cut-in'
        ? 'b-blue'
        : value === 'APQP'
          ? 'b-purple'
          : value === 'R&D / Redesign'
            ? 'b-amber'
            : 'b-gray'
  return <span className={`badge ${cls}`}>{value}</span>
}

export function CoverageBadge({ value }: { value: string | null | undefined }) {
  if (!value) return <span className="muted">—</span>
  const cls =
    value === 'Expired' || value === '< 1M'
      ? 'b-red'
      : value === '1–3M'
        ? 'b-amber'
        : value === '3–6M'
          ? 'b-blue'
          : value === '6–12M' || value === '> 12M'
            ? 'b-green'
            : 'b-gray'
  return <span className={`badge ${cls}`}>{value}</span>
}

export function fmtNum(v: number | null | undefined, digits = 0): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '—'
  return v.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits })
}

export function fmtMoney(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '—'
  return '$' + v.toLocaleString('en-US', { maximumFractionDigits: 0 })
}
