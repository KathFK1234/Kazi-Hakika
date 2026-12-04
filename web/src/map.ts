import type { MapContents, MapEdge, MapNode, NodeKind } from './api'

export const KIND_LABELS: Record<NodeKind, { one: string; many: string }> = {
  center: { one: 'Center', many: 'At the center' },
  skill: { one: 'Skill', many: 'Skills' },
  interest: { one: 'Interest', many: 'Interests' },
  value: { one: 'Value', many: 'Values' },
  energiser: { one: 'Gives energy', many: 'What gives you energy' },
  drainer: { one: 'Drains', many: 'What drains you' },
  role_type: { one: 'Kind of role', many: 'Kinds of role' },
  other: { one: 'Other', many: 'Other' },
}

export const LABEL_MAX = 80
/** The server's limit, until its own answer (max_edges) is in. */
export const MAX_EDGES = 200

/** Without spaces around or doubled inside it, as the server keeps it. */
export const tidy = (label: string) =>
  // By character: slicing a string can cut an emoji in half.
  Array.from(label.trim().split(/\s+/).join(' ')).slice(0, LABEL_MAX).join('').trim()

/** An id no other item has. Not a secret, so any source will do. */
export function newId(nodes: MapNode[]): string {
  const taken = new Set(nodes.map((n) => n.id))
  for (;;) {
    const id = Math.random().toString(36).slice(2, 12).padEnd(10, '0')
    if (!taken.has(id)) return id
  }
}

/**
 * A new item, linked to the center while the map has links to spare.
 * `linked` is false when it couldn't be: the person should be told.
 */
export function addNode(
  map: MapContents,
  label: string,
  kind: NodeKind,
  maxEdges = MAX_EDGES,
): { map: MapContents; id: string; linked: boolean } {
  const id = newId(map.nodes)
  const center = map.nodes.find((n) => n.kind === 'center')
  const wanted = center !== undefined && kind !== 'center'
  const linked = wanted && map.edges.length < maxEdges
  return {
    id,
    linked: linked || !wanted,
    map: {
      nodes: [...map.nodes, { id, label: tidy(label), kind }],
      edges: linked ? [...map.edges, { from: center.id, to: id }] : map.edges,
    },
  }
}

export function removeNode(map: MapContents, id: string): MapContents {
  return {
    nodes: map.nodes.filter((n) => n.id !== id),
    edges: map.edges.filter((e) => e.from !== id && e.to !== id),
  }
}

export function changeNode(map: MapContents, id: string, change: Partial<MapNode>): MapContents {
  return { ...map, nodes: map.nodes.map((n) => (n.id === id ? { ...n, ...change } : n)) }
}

const joins = (e: MapEdge, a: string, b: string) => (e.from === a && e.to === b) || (e.from === b && e.to === a)

export const linked = (map: MapContents, a: string, b: string) => map.edges.some((e) => joins(e, a, b))

export function link(map: MapContents, a: string, b: string, on: boolean): MapContents {
  const rest = map.edges.filter((e) => !joins(e, a, b))
  return { ...map, edges: on ? [...rest, { from: a, to: b }] : rest }
}

export type Change = 'added' | 'removed' | 'same'
export type Compared = { node: MapNode; change: Change; was?: string }

/** Everything in either map: what is new in `after`, what left `before`, and the rest. */
export function compare(before: MapContents, after: MapContents): Compared[] {
  const old = new Map(before.nodes.map((n) => [n.id, n]))
  const now = new Set(after.nodes.map((n) => n.id))
  return [
    ...after.nodes.map((node): Compared => {
      const was = old.get(node.id)
      if (!was) return { node, change: 'added' }
      return was.label === node.label ? { node, change: 'same' } : { node, change: 'same', was: was.label }
    }),
    ...before.nodes.filter((n) => !now.has(n.id)).map((node): Compared => ({ node, change: 'removed' })),
  ]
}

// Where each kind goes around the center, in turns of a circle from the top.
const SECTORS: NodeKind[] = ['role_type', 'skill', 'interest', 'energiser', 'other', 'drainer', 'value']
const RING = 280
const RING_STEP = 175
const ROOM = 190

/** Positions for items that have none: the center in the middle, each kind in
 *  its own slice, in as many rings as it needs. */
export function layout(nodes: MapNode[]): Map<string, { x: number; y: number }> {
  const places = new Map<string, { x: number; y: number }>()
  const slices = SECTORS.map((kind) => nodes.filter((n) => n.kind === kind)).filter((s) => s.length > 0)
  const turn = (2 * Math.PI) / Math.max(slices.length, 1)
  for (const n of nodes) if (n.kind === 'center') places.set(n.id, { x: 0, y: 0 })
  slices.forEach((slice, s) => {
    let ring = 0
    let left = [...slice]
    while (left.length > 0) {
      const radius = RING + ring * RING_STEP
      // As many as fit side by side in this slice of this ring.
      const fit = Math.max(1, Math.floor((radius * turn) / ROOM))
      const row = left.slice(0, fit)
      left = left.slice(fit)
      row.forEach((n, i) => {
        const angle = -Math.PI / 2 + s * turn + ((i + 0.5) / row.length - 0.5) * turn * 0.9
        places.set(n.id, { x: Math.round(radius * Math.cos(angle)), y: Math.round(radius * Math.sin(angle)) })
      })
      ring += 1
    }
  })
  for (const n of nodes) if (n.x !== undefined && n.y !== undefined) places.set(n.id, { x: n.x, y: n.y })
  return places
}
