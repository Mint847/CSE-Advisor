// Phone notifications in the browser: register the service worker, ask for permission and subscribe this device with
// the server's public key. iPhones need iOS 16.4+ and the app opened from the home screen (not a Safari tab).
import { api } from './api'
import { keyBytes } from './pushKey.ts'

export type PushSupport = 'ok' | 'no-sw' | 'not-installed-ios' | 'denied'

export function isIos(): boolean {
  return /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1)
}

export function standalone(): boolean {
  return window.matchMedia?.('(display-mode: standalone)').matches || (navigator as unknown as { standalone?: boolean }).standalone === true
}

export function support(): PushSupport {
  if (!('serviceWorker' in navigator) || !('PushManager' in window) || !('Notification' in window)) {
    return isIos() && !standalone() ? 'not-installed-ios' : 'no-sw'
  }
  if (Notification.permission === 'denied') return 'denied'
  return 'ok'
}

export function registerServiceWorker(): void {
  if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => { /* not over https: no notifications */ })
}

export async function currentSubscription(): Promise<PushSubscription | null> {
  if (!('serviceWorker' in navigator)) return null
  const reg = await navigator.serviceWorker.getRegistration()
  return reg ? await reg.pushManager.getSubscription() : null
}

/** Ask permission (must follow a tap), subscribe, and tell the server. */
export async function turnOn(): Promise<void> {
  const perm = await Notification.requestPermission()
  if (perm !== 'granted') throw new Error('Notifications were not allowed. On iPhone: Settings → Notifications → CSE Advisor.')
  const reg = await navigator.serviceWorker.register('/sw.js')
  await navigator.serviceWorker.ready
  const { key } = await api.pushKey()
  const sub = await reg.pushManager.getSubscription() ?? await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(key) as BufferSource })
  const j = sub.toJSON() as { endpoint: string; keys: { p256dh: string; auth: string } }
  await api.pushSubscribe({ endpoint: j.endpoint, keys: j.keys })
}

export async function turnOff(): Promise<void> {
  const sub = await currentSubscription()
  if (sub) { await api.pushUnsubscribe(sub.endpoint); await sub.unsubscribe() }
}
