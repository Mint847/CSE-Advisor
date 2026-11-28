// Which event-layer marks the chart's switches let through (kept apart from PriceChart so it can be tested in Node).
import type { EventMark } from '../api'

export type EventSwitches = { ev_company: boolean; ev_rates: boolean; ev_macro: boolean; ev_policy: boolean; ev_future: boolean; ev_measured_only: boolean }

const FAMILY_SWITCH: Record<EventMark['family'], keyof EventSwitches> = {
  company: 'ev_company', rates: 'ev_rates', macro: 'ev_macro', policy: 'ev_policy', future: 'ev_future',
}

/** A family's switch; future items also need their own family's switch; by default no grey market-wide pins. */
export function eventsShown(events: EventMark[], sw: EventSwitches): EventMark[] {
  return events.filter(m => {
    if (!sw[FAMILY_SWITCH[m.family]]) return false
    if (m.future && m.route_family && !sw[FAMILY_SWITCH[m.route_family]]) return false
    return !(sw.ev_measured_only && m.link.basis === 'market')
  })
}
