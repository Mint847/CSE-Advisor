// CSE Advisor service worker: shows the phone notifications the server pushes (alerts, the morning brief) and opens
// the app when one is tapped. Nothing is cached here: the app always loads fresh from the Pi.
self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()))

self.addEventListener('push', event => {
  let d = {}
  try { d = event.data ? event.data.json() : {} } catch { d = { body: event.data ? event.data.text() : '' } }
  const title = d.title || 'CSE Advisor'
  // urgent (a breakout with a volume spike, a fake-out on your stock): stays on screen until dismissed, vibrates, and alerts
  // again even if an earlier one with the same tag is still showing
  const urgent = !!d.urgent
  event.waitUntil(self.registration.showNotification(title, {
    body: d.body || '',
    tag: d.tag,
    icon: '/icon-192.png',
    badge: '/icon-192.png',
    data: { url: d.url || '/' },
    requireInteraction: urgent,
    renotify: urgent && !!d.tag,
    silent: false,
    vibrate: urgent ? [300, 120, 300, 120, 600] : undefined,
  }))
})

self.addEventListener('notificationclick', event => {
  event.notification.close()
  const url = (event.notification.data && event.notification.data.url) || '/'
  event.waitUntil((async () => {
    const all = await self.clients.matchAll({ type: 'window', includeUncontrolled: true })
    for (const c of all) {
      if ('focus' in c) { await c.focus(); if ('navigate' in c) { try { await c.navigate(url) } catch { /* cross-origin */ } } return }
    }
    if (self.clients.openWindow) await self.clients.openWindow(url)
  })())
})
