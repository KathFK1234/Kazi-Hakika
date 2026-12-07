import { createContext, useContext } from 'react'
import type { Features, Links } from './api'

/** Which optional features the server has switched on (from /api/meta). */
export const FeaturesContext = createContext<Features>({ dira: false, connector: false })

export const useFeatures = () => useContext(FeaturesContext)

export const NO_LINKS: Links = { feedback: null, tip_kenya: null, tip_international: null }

/** The owner's own links (from /api/meta). */
export const LinksContext = createContext<Links>(NO_LINKS)

export const useLinks = () => useContext(LinksContext)
