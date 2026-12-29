import { lazy, Suspense, useEffect, useId, useMemo, useRef, useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { askFirst } from '../askFirst'
import { api, NODE_KINDS, type MapContents, type MapNode, type MapOverview, type MapRole, type NodeKind } from '../api'
import { FormError } from '../components/Field'
import { formatDate } from '../dates'
import { errorMessage } from '../errors'
import { addNode, changeNode, compare, KIND_LABELS, LABEL_MAX, link, linked, removeNode, tidy } from '../map'
import { useTitle } from '../useTitle'
import { Loading } from '../components/Loading'

// The drawing library is big and only this page needs it, and only if opened.
const MapCanvas = lazy(() => import('../components/MapCanvas'))

export function MapPage() {
  useTitle('Career map')
  const [data, setData] = useState<MapOverview | null>(null)
  const [draft, setDraft] = useState<MapContents | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let active = true
    api.diraMap().then(
      (d) => {
        if (!active) return
        setData(d)
        setDraft(d.map && { nodes: d.map.nodes, edges: d.map.edges })
      },
      (e: unknown) => {
        if (active) setError(errorMessage(e))
      },
    )
    return () => {
      active = false
    }
  }, [])

  async function start() {
    setError(null)
    try {
      setDraft(await api.mapSeed())
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  if (data === null) return error ? <FormError message={error} /> : <Loading />

  return (
    <div className="dira career-map">
      <p className="lone">
        <Link to="/dira">← Dira</Link>
      </p>
      <h1>Career map</h1>
      <p className="lead-small">
        Where you&apos;re heading, with what you&apos;re good at, drawn to and worn out by around it. A copy is kept at
        each check-in, so you can see how it changes.
      </p>
      <FormError message={error} />
      {draft === null ? (
        <div className="empty">
          <p>
            No map yet. We can draft one from your latest check-in and the tags on your roles. You change it before
            anything is saved.
          </p>
          <button type="button" className="primary" onClick={() => void start()}>
            Start my map
          </button>
        </div>
      ) : (
        <Editor
          data={data}
          draft={draft}
          setDraft={setDraft}
          onSaved={(map, accepted) =>
            setData((d) => d && { ...d, map, suggestions: d.suggestions.filter((s) => !accepted.includes(s.id)) })
          }
          onDismissed={(id) => setData((d) => d && { ...d, suggestions: d.suggestions.filter((s) => s.id !== id) })}
          onDeleted={() => {
            setData((d) => d && { ...d, map: null, suggestions: [] })
            setDraft(null)
          }}
        />
      )}
      <Snapshots
        data={data}
        onDeleted={(id) => setData((d) => d && { ...d, snapshots: d.snapshots.filter((s) => s.id !== id) })}
      />
    </div>
  )
}

/** Said after "Added X." when the map had no link to spare for it. */
const unlinked = (linked: boolean, max: number) =>
  linked ? '' : ` It isn't linked to the center: the map already has ${max} links. Remove one to link it.`

const same = (a: MapContents, b: MapContents | null) =>
  b !== null && JSON.stringify([a.nodes, a.edges]) === JSON.stringify([b.nodes, b.edges])

function Editor({
  data,
  draft,
  setDraft,
  onSaved,
  onDismissed,
  onDeleted,
}: {
  data: MapOverview
  draft: MapContents
  setDraft: (map: MapContents) => void
  onSaved: (map: MapContents & { version: number }, accepted: string[]) => void
  onDismissed: (id: string) => void
  onDeleted: () => void
}) {
  const [view, setView] = useState<'list' | 'map'>('list')
  // Suggestions taken into the draft: marked accepted when it is saved.
  const [accepted, setAccepted] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState('')
  const addRef = useRef<HTMLInputElement>(null)
  const latest = useRef(draft)
  useEffect(() => {
    latest.current = draft
  }, [draft])
  const changed = !same(draft, data.map)
  const full = draft.nodes.length >= data.max_nodes
  const waiting = data.suggestions.filter((s) => !accepted.includes(s.id))

  // Closing the tab would lose what isn't saved.
  useEffect(() => {
    if (!changed) return
    // Set while the link is followed after all.
    let sure = false
    const ask = (event: BeforeUnloadEvent) => event.preventDefault()
    // So would following a link inside the app, which closes nothing.
    const leave = (event: MouseEvent) => {
      const to = event.target instanceof Element ? event.target.closest('a[href]') : null
      if (!to || to.getAttribute('target') === '_blank' || to.getAttribute('href')?.startsWith('#')) return
      if (sure) return
      event.preventDefault()
      event.stopPropagation()
      const text = "What you changed won't be kept."
      void askFirst({ title: 'Leave without saving your map?', text, yes: 'Leave', no: 'Stay' }).then((yes) => {
        if (!yes) return
        sure = true
        ;(to as HTMLElement).click()
        sure = false
      })
    }
    window.addEventListener('beforeunload', ask)
    document.addEventListener('click', leave, true)
    return () => {
      window.removeEventListener('beforeunload', ask)
      document.removeEventListener('click', leave, true)
    }
  }, [changed])

  function edit(map: MapContents, said: string) {
    setDraft(map)
    setNotice(said)
  }

  async function save() {
    if (busy || !changed) return
    setBusy(true)
    setError(null)
    setNotice('')
    try {
      const { nodes, edges, version } = await api.saveMap(draft, data.map?.version ?? 0, accepted)
      onSaved({ nodes, edges, version }, accepted)
      setAccepted((now) => now.filter((id) => !accepted.includes(id)))
      // What was changed while it was on its way is still to be saved.
      if (latest.current === draft) {
        setDraft({ nodes, edges })
        setNotice('Map saved.')
      } else {
        setNotice('Map saved, but not what you changed since.')
      }
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  async function remove() {
    const text = "Everything suggested for it goes too, and this can't be undone. Copies kept at check-ins stay until you delete them."
    if (!(await askFirst({ title: 'Delete your map?', text, yes: 'Delete' }))) return
    setError(null)
    try {
      await api.deleteMap()
      onDeleted()
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  async function dismiss(id: string) {
    setError(null)
    try {
      await api.dismissSuggestion(id)
      onDismissed(id)
      setNotice('Suggestion dismissed.')
      addRef.current?.focus()
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  return (
    <>
      {waiting.length > 0 && (
        <section className="map-suggestions" aria-labelledby="sugg-h">
          <h2 id="sugg-h">Suggested by your AI app</h2>
          <p className="hint">Nothing is on your map unless you accept it and save.</p>
          <ul>
            {waiting.map((s) => (
              <li key={s.id}>
                <p>
                  <span className="badge">{KIND_LABELS[s.node.kind].one}</span> <strong>
                    {/* bdi: a right-to-left label cannot rearrange our words around it. */}
                    <bdi>{s.node.label}</bdi>
                  </strong>
                </p>
                <p>
                <bdi>{s.reason}</bdi>
              </p>
                <div className="form-actions">
                  <button
                    type="button"
                    disabled={full}
                    aria-label={`Accept: ${s.node.label}`}
                    onClick={() => {
                      const added = addNode(draft, s.node.label, s.node.kind, data.max_edges)
                      edit(added.map, `Added ${s.node.label}.${unlinked(added.linked, data.max_edges)} Save to keep it.`)
                      setAccepted((list) => [...list, s.id])
                      addRef.current?.focus()
                    }}
                  >
                    Accept
                  </button>
                  <button type="button" aria-label={`Dismiss: ${s.node.label}`} onClick={() => void dismiss(s.id)}>
                    Dismiss
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}

      <div className="toolbar">
        <div className="segmented" role="group" aria-label="View">
          <button type="button" aria-pressed={view === 'list'} onClick={() => setView('list')}>
            List
          </button>
          <button type="button" aria-pressed={view === 'map'} onClick={() => setView('map')}>
            Map
          </button>
        </div>
      </div>

      {view === 'map' ? (
        <>
          <p className="hint">A picture of the list. Move it with a finger or the mouse, and zoom with the buttons.</p>
          <Suspense fallback={<Loading>Drawing…</Loading>}>
            <MapCanvas
              map={draft}
              onMove={(id, x, y) => edit(changeNode(draft, id, { x, y }), 'Moved. Save to keep it there.')}
            />
          </Suspense>
        </>
      ) : (
        <>
          <AddItem
            draft={draft}
            full={full}
            max={data.max_nodes}
            inputRef={addRef}
            onAdd={(label, kind) => {
              const added = addNode(draft, label, kind, data.max_edges)
              edit(added.map, `Added ${label}.${unlinked(added.linked, data.max_edges)}`)
            }}
          />
          {NODE_KINDS.map((kind) => {
            const nodes = draft.nodes.filter((n) => n.kind === kind)
            if (nodes.length === 0) return null
            return (
              <section key={kind} aria-labelledby={`kind-${kind}`}>
                <h2 id={`kind-${kind}`}>
                  {KIND_LABELS[kind].many} <span className="count">({nodes.length})</span>
                </h2>
                <ul className="map-list">
                  {nodes.map((node) => (
                    <li key={node.id}>
                      <Item
                        node={node}
                        draft={draft}
                        roles={data.roles}
                        maxEdges={data.max_edges}
                        onChange={edit}
                        onRemove={() => {
                          edit(removeNode(draft, node.id), `Removed ${node.label}.`)
                          // Its buttons are gone: focus must land somewhere.
                          addRef.current?.focus()
                        }}
                      />
                    </li>
                  ))}
                </ul>
              </section>
            )
          })}
        </>
      )}

      <div className={`map-save${changed ? ' unsaved' : ''}`}>
        <FormError message={error} />
        <p role="status">{notice}</p>
        <div className="form-actions">
          {/* aria-disabled: a disabled button would drop the focus it has just been pressed with. */}
          <button type="button" className="primary" aria-disabled={busy || !changed} onClick={() => void save()}>
            {busy ? 'Saving…' : changed ? 'Save map' : 'Saved'}
          </button>
          {data.map && (
            <button type="button" className="danger" onClick={() => void remove()}>
              Delete map
            </button>
          )}
        </div>
      </div>
    </>
  )
}

function AddItem({
  draft,
  full,
  max,
  inputRef,
  onAdd,
}: {
  draft: MapContents
  full: boolean
  max: number
  inputRef: React.RefObject<HTMLInputElement | null>
  onAdd: (label: string, kind: NodeKind) => void
}) {
  const id = useId()
  const [label, setLabel] = useState('')
  const hasCenter = draft.nodes.some((n) => n.kind === 'center')
  const kinds = NODE_KINDS.filter((k) => k !== 'center' || !hasCenter)
  const [chosen, setChosen] = useState<NodeKind>('skill')
  const kind = kinds.includes(chosen) ? chosen : 'skill'

  function add(event: FormEvent) {
    event.preventDefault()
    const text = tidy(label)
    if (!text || full) return
    onAdd(text, kind)
    setLabel('')
  }

  return (
    <form className="entry-form" onSubmit={add} aria-label="Add to the map">
      <div className="field">
        <label htmlFor={`${id}-kind`}>Kind</label>
        <select id={`${id}-kind`} value={kind} onChange={(e) => setChosen(e.target.value as NodeKind)}>
          {kinds.map((k) => (
            <option key={k} value={k}>
              {KIND_LABELS[k].one}
            </option>
          ))}
        </select>
      </div>
      <div className="field">
        <label htmlFor={`${id}-label`}>What to add</label>
        <input id={`${id}-label`} ref={inputRef} maxLength={LABEL_MAX} value={label} onChange={(e) => setLabel(e.target.value)} />
      </div>
      <button disabled={full}>Add</button>
      {full && <p className="hint">A map holds {max} items. Remove one to add another.</p>}
    </form>
  )
}

function Item({
  node,
  draft,
  roles,
  maxEdges,
  onChange,
  onRemove,
}: {
  node: MapNode
  draft: MapContents
  roles: MapRole[]
  maxEdges: number
  onChange: (map: MapContents, said: string) => void
  onRemove: () => void
}) {
  const id = useId()
  const [open, setOpen] = useState(false)
  const [name, setName] = useState(node.label)
  const others = draft.nodes.filter((n) => n.id !== node.id)
  const mine = node.application_ids ?? []
  const links = others.filter((o) => linked(draft, node.id, o.id)).length
  const shownRoles = roles.filter((r) => mine.includes(r.id))

  function rename(event: FormEvent) {
    event.preventDefault()
    const label = tidy(name)
    setName(label || node.label)
    if (label && label !== node.label) onChange(changeNode(draft, node.id, { label }), `Renamed to ${label}.`)
  }

  function role(roleId: string, on: boolean) {
    const ids = on ? [...mine, roleId] : mine.filter((r) => r !== roleId)
    onChange(changeNode(draft, node.id, { application_ids: ids.length ? ids : undefined }), on ? 'Role linked.' : 'Role unlinked.')
  }

  return (
    // Every item can link to every other: 120 of them open at once would be
    // 14,000 checkboxes, so an item's controls are there only while it's open.
    <details className="map-item" open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>
        {node.label}{' '}
        <span className="hint">
          {links > 0 && `${links} link${links === 1 ? '' : 's'}`}
          {links > 0 && shownRoles.length > 0 && ', '}
          {shownRoles.length > 0 && `${shownRoles.length} role${shownRoles.length === 1 ? '' : 's'}`}
        </span>
      </summary>
      {open && (
        <>
      <form className="map-rename" onSubmit={rename}>
        <div className="field">
          <label htmlFor={id}>Name</label>
          <input id={id} maxLength={LABEL_MAX} value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        <button>Rename</button>
      </form>
      {others.length > 0 && (
        <fieldset className="map-links">
          <legend>Linked to</legend>
          {others.map((o) => {
            const on = linked(draft, node.id, o.id)
            return (
              <label className="check" key={o.id}>
                <input
                  type="checkbox"
                  checked={on}
                  disabled={!on && draft.edges.length >= maxEdges}
                  onChange={(e) =>
                    onChange(link(draft, node.id, o.id, e.target.checked), e.target.checked ? `Linked to ${o.label}.` : `Unlinked from ${o.label}.`)
                  }
                />
                {o.label}
              </label>
            )
          })}
        </fieldset>
      )}
      {roles.length > 0 && (
        <fieldset className="map-links">
          <legend>About these roles (up to 20)</legend>
          {roles.map((r) => (
            <label className="check" key={r.id}>
              <input
                type="checkbox"
                checked={mine.includes(r.id)}
                disabled={!mine.includes(r.id) && mine.length >= 20}
                onChange={(e) => role(r.id, e.target.checked)}
              />
              {r.role_title} at {r.company_name}
            </label>
          ))}
        </fieldset>
      )}
      <button type="button" className="danger" onClick={onRemove} aria-label={`Remove ${node.label}`}>
        Remove
      </button>
        </>
      )}
    </details>
  )
}

const NOW = 'now'
const WORD = { added: 'New', removed: 'Removed', same: 'Unchanged' } as const

function Snapshots({ data, onDeleted }: { data: MapOverview; onDeleted: (id: string) => void }) {
  const id = useId()
  const { snapshots, max_snapshots } = data
  const choices = [...(data.map ? [{ id: NOW, name: 'Now (as saved)' }] : []), ...snapshots.map((s) => ({ id: s.id, name: formatDate(s.taken_on) }))]
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const older = choices.some((c) => c.id === from) ? from : (choices[choices.length - 1]?.id ?? '')
  const newer = choices.some((c) => c.id === to) ? to : (choices[0]?.id ?? '')
  // Snapshots never change, so each is fetched once.
  const [loaded, setLoaded] = useState<Record<string, MapContents>>({})
  const [error, setError] = useState<string | null>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const saved = data.map

  useEffect(() => {
    let active = true
    if (choices.length < 2) return
    for (const want of [older, newer]) {
      if (want === NOW || loaded[want]) continue
      api.mapSnapshot(want).then(
        (map) => {
          if (active) setLoaded((all) => ({ ...all, [want]: map }))
        },
        (e: unknown) => {
          if (active) setError(errorMessage(e))
        },
      )
    }
    return () => {
      active = false
    }
  }, [older, newer, loaded, choices.length])

  async function remove(snapshot: { id: string; taken_on: string }) {
    if (!(await askFirst({ title: `Delete the copy from ${formatDate(snapshot.taken_on)}?`, text: "This can't be undone.", yes: 'Delete' }))) return
    setError(null)
    try {
      await api.deleteSnapshot(snapshot.id)
      onDeleted(snapshot.id)
      heading.current?.focus()
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  const before = older === NOW ? saved : loaded[older]
  const after = newer === NOW ? saved : loaded[newer]
  if (snapshots.length === 0) return null

  return (
    <section aria-labelledby={`${id}-h`}>
      <h2 id={`${id}-h`} ref={heading} tabIndex={-1}>
        How it has changed
      </h2>
      <p className="hint">
        A copy is kept at each check-in, {max_snapshots} at most.
        {snapshots.length >= max_snapshots && ' You have that many: your next check-in removes the oldest one.'}
      </p>
      <FormError message={error} />
      {choices.length >= 2 && (
        <>
          <div className="field-row">
            {[
              { key: 'from', label: 'From', value: older, set: setFrom },
              { key: 'to', label: 'To', value: newer, set: setTo },
            ].map((s) => (
              <div className="field" key={s.key}>
                <label htmlFor={`${id}-${s.key}`}>{s.label}</label>
                <select id={`${id}-${s.key}`} value={s.value} onChange={(e) => {
                    setError(null)
                    s.set(e.target.value)
                  }}>
                  {choices.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </div>
            ))}
          </div>
          {before && after ? <Comparison before={before} after={after} /> : !error && <Loading />}
        </>
      )}
      <details>
        <summary>Delete a copy</summary>
        <ul className="entries">
          {snapshots.map((s) => (
            <li key={s.id}>
              {formatDate(s.taken_on)}{' '}
              <span className="hint">
                {s.nodes} item{s.nodes === 1 ? '' : 's'}
              </span>
              <span className="entry-actions">
                <button type="button" className="link" aria-label={`Delete the copy from ${formatDate(s.taken_on)}`} onClick={() => void remove(s)}>
                  Delete
                </button>
              </span>
            </li>
          ))}
        </ul>
      </details>
    </section>
  )
}

function Comparison({ before, after }: { before: MapContents; after: MapContents }) {
  const [drawn, setDrawn] = useState(false)
  const items = useMemo(() => compare(before, after), [before, after])
  const changes = useMemo(() => new Map(items.map((i) => [i.node.id, i.change])), [items])
  // Both maps' items, drawn together; links of both, each once.
  const both = useMemo((): MapContents => {
    const key = (e: { from: string; to: string }) => [e.from, e.to].sort().join(' ')
    const edges = new Map([...before.edges, ...after.edges].map((e) => [key(e), e]))
    return { nodes: items.map((i) => i.node), edges: [...edges.values()] }
  }, [items, before, after])
  const order = { added: 0, removed: 1, same: 2 }
  const sorted = [...items].sort((a, b) => order[a.change] - order[b.change])
  const count = (c: 'added' | 'removed') => items.filter((i) => i.change === c).length
  return (
    <>
      <p role="status">
        {count('added')} new, {count('removed')} removed.
      </p>
      <ul className="map-diff">
        {sorted.map(({ node, change, was }) => (
          <li key={node.id} className={`diff-${change}`}>
            <span className="badge">{WORD[change]}</span> {node.label}{' '}
            <span className="hint">
              {KIND_LABELS[node.kind].one}
              {was && `, was “${was}”`}
            </span>
          </li>
        ))}
      </ul>
      <button type="button" aria-expanded={drawn} onClick={() => setDrawn((d) => !d)}>
        {drawn ? 'Hide the picture' : 'Show as a picture'}
      </button>
      {drawn && (
        <Suspense fallback={<Loading>Drawing…</Loading>}>
          <MapCanvas map={both} changes={changes} />
        </Suspense>
      )}
    </>
  )
}
