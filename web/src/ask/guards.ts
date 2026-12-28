import { KISWAHILI_PATTERNS } from './kiswahiliGuard'
import { SAFE_ANSWER } from './prompt'

/** AI Connect's guards as both chats use them. */
export const guardsFor = (scope: string) => ({
  scope,
  safeAnswer: SAFE_ANSWER,
  // A whole job ad can be pasted, as on /check.
  maxInputLength: 10_000,
  questionPatterns: KISWAHILI_PATTERNS,
})
