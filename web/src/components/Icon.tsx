/** Line icons for the pane, drawn here so they cost no package or request.
 *  Always beside a word, so they are hidden from screen readers. */
const PATHS = {
  applications: 'M4 5h4v14H4zM10 5h4v9h-4zM16 5h4v6h-4z',
  board: 'M4 6h16M4 12h16M4 18h10',
  check: 'M12 3l7 3v5c0 4.6-2.9 8-7 10-4.1-2-7-5.4-7-10V6zM9 11.5l2.2 2.2L15.5 9.5',
  ask: 'M5 5h14a1.5 1.5 0 0 1 1.5 1.5v8A1.5 1.5 0 0 1 19 16h-7l-5 4v-4H5a1.5 1.5 0 0 1-1.5-1.5v-8A1.5 1.5 0 0 1 5 5zM8 9h8M8 12.2h5',
  dira: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM15.5 8.5l-2 5-5 2 2-5z',
  moderation: 'M5 21V4M5 5h12l-2.5 4L17 13H5',
  settings: 'M4 7h9M17 7h3M4 17h3M11 17h9M15 5v4M9 15v4',
  signin: 'M14 4h5v16h-5M4 12h11M11 8l4 4-4 4',
  signup: 'M10 4a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM3 20c.6-3.4 3.4-5 7-5M17 13v7M13.5 16.5h7',
  signout: 'M10 4H5v16h5M20 12H9M16 8l4 4-4 4',
  home: 'M4 11.2L12 4.5l8 6.7V19a1 1 0 0 1-1 1h-4.5v-5.5h-5V20H5a1 1 0 0 1-1-1z',
  profile: 'M12 4.5a3.75 3.75 0 1 0 0 7.5 3.75 3.75 0 0 0 0-7.5zM4.5 20c.6-3.4 3.6-5.2 7.5-5.2s6.9 1.8 7.5 5.2',
  fold: 'M4 5h16v14H4zM9.5 5v14M16 9.5L13.5 12l2.5 2.5',
  light: 'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 3v1.5M12 19.5V21M3 12h1.5M19.5 12H21M5.6 5.6l1.1 1.1M17.3 17.3l1.1 1.1M18.4 5.6l-1.1 1.1M6.7 17.3l-1.1 1.1',
  dark: 'M19.5 14.5A8 8 0 0 1 9.5 4.5a8 8 0 1 0 10 10z',
  // The brand's: a briefcase with a check mark, as in the site icon.
  mark: 'M9 7V5.6A1.6 1.6 0 0 1 10.6 4h2.8A1.6 1.6 0 0 1 15 5.6V7M5 7h14a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2zM8.5 13.4l2.5 2.5 4.7-4.9',
}

export type IconName = keyof typeof PATHS

export function Icon({ name }: { name: IconName }) {
  return (
    <svg className={`icon icon-${name}`} viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path d={PATHS[name]} />
    </svg>
  )
}
