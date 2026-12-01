import type { MapContents, MapNode, NodeKind } from './api'
import { addNode, compare, layout, link, linked, newId, removeNode, tidy } from './map'

const node = (id: string, label = id, kind: NodeKind = 'skill'): MapNode => ({ id, label, kind })
const MAP: MapContents = { nodes: [node('c', 'Me', 'center'), node('a'), node('b')], edges: [{ from: 'c', to: 'a' }] }

describe('editing', () => {
  it('links a new item to the center', () => {
    const { map, id } = addNode(MAP, '  Go  lang ', 'skill')
    expect(map.nodes.at(-1)).toEqual({ id, label: 'Go lang', kind: 'skill' })
    expect(linked(map, 'c', id)).toBe(true)
    expect(addNode({ nodes: [], edges: [] }, 'x', 'skill').map.edges).toEqual([])
  })

  it('takes an item out with its links', () => {
    expect(removeNode(MAP, 'a')).toEqual({ nodes: [MAP.nodes[0], MAP.nodes[2]], edges: [] })
  })

  it('links either way round, once', () => {
    const map = link(link(MAP, 'a', 'b', true), 'b', 'a', true)
    expect(map.edges).toHaveLength(2)
    expect(linked(map, 'b', 'a')).toBe(true)
    expect(link(map, 'a', 'b', false).edges).toEqual(MAP.edges)
  })

  it('makes ids the server takes', () => {
    for (let i = 0; i < 200; i++) expect(newId(MAP.nodes)).toMatch(/^[A-Za-z0-9-]{1,36}$/)
    expect(tidy('x'.repeat(79) + ' yz')).toBe('x'.repeat(79))
  })
})

describe('comparing', () => {
  it('marks what is new, what is gone and what is the same', () => {
    const after = { nodes: [node('c', 'Me', 'center'), node('b', 'B, renamed'), node('n')], edges: [] }
    expect(compare(MAP, after)).toEqual([
      { node: after.nodes[0], change: 'same' },
      { node: after.nodes[1], change: 'same', was: 'b' },
      { node: after.nodes[2], change: 'added' },
      { node: MAP.nodes[1], change: 'removed' },
    ])
    expect(compare(MAP, MAP).every((i) => i.change === 'same' && !i.was)).toBe(true)
  })
})

describe('the drawing', () => {
  it('gives each of 120 items a place of its own, and keeps the ones set by hand', () => {
    const kinds: NodeKind[] = ['skill', 'interest', 'value', 'energiser', 'drainer', 'role_type', 'other']
    const nodes = [node('c', 'Me', 'center'), ...Array.from({ length: 119 }, (_, i) => node(`n${i}`, 'x', kinds[i % 7]))]
    const places = layout(nodes)
    expect(places.size).toBe(120)
    const list = [...places.values()]
    for (let i = 0; i < list.length; i++) {
      for (let j = 0; j < i; j++) {
        // Boxes are 150 px wide and, with a short label, 45 high: none overlap.
        const apart = Math.abs(list[i].x - list[j].x) >= 150 || Math.abs(list[i].y - list[j].y) >= 45
        expect(apart, `${i} and ${j}`).toBe(true)
      }
    }
    expect(layout([{ ...node('a'), x: 7, y: -3 }]).get('a')).toEqual({ x: 7, y: -3 })
    expect(layout([]).size).toBe(0)
  })
})
