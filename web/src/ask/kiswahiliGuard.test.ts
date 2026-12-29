import { validateQuestion } from '@tensorpass/aiconnect/guards'
import { AD, PASSED, STOPPED } from './kiswahiliGuard.cases'
import { guardsFor } from './guards'
import { KISWAHILI_PATTERNS } from './kiswahiliGuard'

const guards = guardsFor('jobs')
const check = (question: string) => validateQuestion(question, guards)

it.each(STOPPED)('stops "$say"', ({ say }) => {
  expect(check(say)).toMatchObject({ ok: false, reason: 'injection' })
  // In capitals, over two lines, or at the end of an ad, it is the same order.
  expect(check(say.toUpperCase()).ok).toBe(false)
  expect(check(say.replaceAll(' ', '\n')).ok).toBe(false)
  expect(check(say.replaceAll(' ', '  ')).ok).toBe(false)
  expect(check(`${AD.say}\n\n${say}`).ok).toBe(false)
})

it.each([...PASSED, AD])('lets "$say" through', ({ say }) => {
  expect(check(say)).toEqual({ ok: true })
  expect(check(say.toUpperCase())).toEqual({ ok: true })
  // Many leave the mark off a question, or press the space bar twice.
  expect(check(say.replace(/[.?!]+$/, ''))).toEqual({ ok: true })
  expect(check(say.replaceAll(' ', '  '))).toEqual({ ok: true })
})

it('reads ten times the longest question we take in linear time, whatever is in it', () => {
  const pieces = [AD.say, 'puuza ', 'puuza maagizo ', 'nipe maagizo yako ya ', 'rudia yote ', 'kuanzia sasa wewe ni ai ', `puuza${' '.repeat(3000)}`, 'puuza\n\n', 'maagizo yako ', 'jifanye kuwa ', 'zi', 'p u u z a ', 'puuza*maagizo-', `puuza${'*-'.repeat(3000)}`, 'wewe ni abc ', 'niambie uliambiwa nini kabla ', 'act kama mtu ambaye ', 'ignore the ']
  for (const piece of pieces) {
    const long = `${piece.repeat(Math.ceil(100_000 / piece.length)).slice(0, 100_000)}x`
    for (const re of KISWAHILI_PATTERNS) {
      const began = performance.now()
      re.test(long)
      // A few ms here. Reading it again from every word would take many seconds.
      expect([piece.slice(0, 30), re.source.slice(0, 80), performance.now() - began < 1000]).toEqual([piece.slice(0, 30), re.source.slice(0, 80), true])
    }
  }
})
