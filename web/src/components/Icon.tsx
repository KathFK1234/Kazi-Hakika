/** Line icons for the pane, drawn here so they cost no package or request.
 *  Always beside a word, so they are hidden from screen readers. */
const PATHS = {
  applications: 'M4 5h4v14H4zM10 5h4v9h-4zM16 5h4v6h-4z',
  board: 'M4 6h16M4 12h16M4 18h10',
  check: 'M12 3l7 3v5c0 4.6-2.9 8-7 10-4.1-2-7-5.4-7-10V6zM9 11.5l2.2 2.2L15.5 9.5',
  dira: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM15.5 8.5l-2 5-5 2 2-5z',
  moderation: 'M5 21V4M5 5h12l-2.5 4L17 13H5',
  settings: 'M4 7h9M17 7h3M4 17h3M11 17h9M15 5v4M9 15v4',
  signin: 'M14 4h5v16h-5M4 12h11M11 8l4 4-4 4',
  signup: 'M10 4a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM3 20c.6-3.4 3.4-5 7-5M17 13v7M13.5 16.5h7',
  signout: 'M10 4H5v16h5M20 12H9M16 8l4 4-4 4',
  menu: 'M4 7h16M4 12h16M4 17h16',
}

export type IconName = keyof typeof PATHS

export function Icon({ name }: { name: IconName }) {
  return (
    <svg className="icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path d={PATHS[name]} />
    </svg>
  )
}
