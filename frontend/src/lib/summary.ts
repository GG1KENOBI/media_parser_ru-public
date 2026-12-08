import { useSyncExternalStore } from 'react'
import type { NewsItem } from './api'

const KEY = 'gena.summary'

export function summaryKey(n: NewsItem) {
  return `${n.caption}|${n.pub_date}`
}

function load(): NewsItem[] {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || '[]')
    return Array.isArray(raw) ? raw : []
  } catch {
    return []
  }
}

let items: NewsItem[] = load()
const listeners = new Set<() => void>()

function emit() {
  localStorage.setItem(KEY, JSON.stringify(items))
  listeners.forEach((fn) => fn())
}

function subscribe(fn: () => void) {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

export function useSummary() {
  return useSyncExternalStore(
    subscribe,
    () => items,
    () => items,
  )
}

export function addToSummary(newItems: NewsItem[]) {
  const map = new Map(items.map((n) => [summaryKey(n), n]))
  for (const n of newItems) map.set(summaryKey(n), n)
  items = [...map.values()]
  emit()
}

export function removeFromSummary(keys: string[]) {
  const drop = new Set(keys)
  items = items.filter((n) => !drop.has(summaryKey(n)))
  emit()
}

export function clearSummary() {
  items = []
  emit()
}
