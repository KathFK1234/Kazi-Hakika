import { useState } from 'react'
import { Controls, Handle, Position, ReactFlow, type Edge, type Node, type NodeProps } from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import type { MapContents } from '../api'
import { KIND_LABELS, layout, type Change } from '../map'

type Data = { label: string; kind: string; change: Change }

function Item({ data }: NodeProps<Node<Data>>) {
  return (
    <div className={`map-node map-${data.kind} map-${data.change}`}>
      <Handle type="target" position={Position.Top} isConnectable={false} />
      <span className="map-node-kind">
        {KIND_LABELS[data.kind as keyof typeof KIND_LABELS].one}
        {data.change === 'added' && ' · new'}
        {data.change === 'removed' && ' · removed'}
      </span>
      <span className="map-node-label">{data.label}</span>
      <Handle type="source" position={Position.Bottom} isConnectable={false} />
    </div>
  )
}

const TYPES = { item: Item }

/** The map drawn. Only looked at and moved around; with a mouse, items can be
 *  dragged too. Everything it shows is in the list, for those who can't see it. */
export default function MapCanvas({
  map,
  changes,
  onMove,
}: {
  map: MapContents
  changes?: Map<string, Change>
  /** Left out where the picture is only for looking at. */
  onMove?: (id: string, x: number, y: number) => void
}) {
  // A finger pans; dragging items is for a mouse (SPEC 3c.4).
  const [mouse] = useState(() => window.matchMedia?.('(hover: hover) and (pointer: fine)').matches ?? false)
  const draggable = mouse && onMove !== undefined
  const places = layout(map.nodes)
  const nodes: Node<Data>[] = map.nodes.map((n) => ({
    id: n.id,
    type: 'item',
    position: places.get(n.id) ?? { x: 0, y: 0 },
    data: { label: n.label, kind: n.kind, change: changes?.get(n.id) ?? 'same' },
  }))
  const edges: Edge[] = map.edges.map((e) => ({ id: `${e.from}-${e.to}`, source: e.from, target: e.to, type: 'straight' }))
  // Drawn afresh when what it shows changes, not when something is dragged.
  const shown = JSON.stringify([nodes.map((n) => [n.id, n.data]), map.edges])
  return (
    <div className="map-canvas">
      <ReactFlow
        key={shown}
        defaultNodes={nodes}
        defaultEdges={edges}
        nodeTypes={TYPES}
        onNodeDragStop={(_, n) => onMove?.(n.id, Math.round(n.position.x), Math.round(n.position.y))}
        nodesDraggable={draggable}
        nodesConnectable={false}
        nodesFocusable={false}
        edgesFocusable={false}
        elementsSelectable={false}
        zoomOnScroll={false}
        preventScrolling={false}
        minZoom={0.1}
        fitView
      >
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  )
}
