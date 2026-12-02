import type { MapContents, MapNode } from './api'
import { addNode, MAX_EDGES, tidy } from './map'

it('cuts a long label between characters, never through one', () => {
  const label = 'x' + '😀'.repeat(79)
  expect(tidy(label)).toBe(label)
  expect(tidy('😀'.repeat(90))).toBe('😀'.repeat(80))
  expect(tidy('x' + '😀'.repeat(90))).toBe('x' + '😀'.repeat(79))
})

it('adds an item without a link when the map has all the links it can hold', () => {
  const nodes: MapNode[] = [
    { id: 'c', label: 'Me', kind: 'center' },
    ...Array.from({ length: 100 }, (_, i): MapNode => ({ id: `n${i}`, label: 'x', kind: 'skill' })),
  ]
  const edges = Array.from({ length: 100 }, (_, i) => ({ from: 'c', to: `n${i}` }))
  for (let i = 1; edges.length < MAX_EDGES; i++) edges.push({ from: 'n0', to: `n${i}` })
  const full: MapContents = { nodes, edges }
  const { map } = addNode(full, 'One more', 'skill')
  expect(map.nodes).toHaveLength(102)
  expect(map.edges).toHaveLength(MAX_EDGES)
})
