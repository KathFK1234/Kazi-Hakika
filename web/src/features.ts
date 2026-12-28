import { createContext, useContext } from 'react'
import type { Features, Links } from './api'

/** Which optional features the server has switched on (from /api/meta). */
export const FeaturesContext = createContext<Features>({ dira: false, connector: false })

/** Whether the server has said which features are on. Until then the list above
 *  says "off" for all of them, so don't put that into words: use WhenKnown. */
export type MetaState = { state: 'loading' | 'ready' | 'failed'; retry: () => void }
export const MetaStateContext = createContext<MetaState>({ state: 'ready', retry: () => {} })
export const useMetaState = () => useContext(MetaStateContext)

export const useFeatures = () => useContext(FeaturesContext)

export const NO_LINKS: Links = { feedback: null, tip_kenya: null, tip_international: null }

/** The owner's own links (from /api/meta). */
export const LinksContext = createContext<Links>(NO_LINKS)

export const useLinks = () => useContext(LinksContext)
