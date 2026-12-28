import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { FeaturesContext } from '../features'
import { PrivacyPage } from '../pages/PrivacyPage'
import ChatPrivacy from './ChatPrivacy'

function open(assistant: boolean) {
  render(
    <MemoryRouter>
      <FeaturesContext.Provider value={{ dira: false, connector: false, assistant }}>
        <PrivacyPage />
      </FeaturesContext.Provider>
    </MemoryRouter>,
  )
}

it('says nothing about a chat that is off', () => {
  open(false)
  expect(document.body).not.toHaveTextContent(/chat,|the chat|TensorPass|OpenRouter/i)
  expect(document.body).toHaveTextContent('Nothing is used for tracking.')
  expect(document.body).toHaveTextContent('to stop password guessing and overuse, and')
  expect(document.body).toHaveTextContent('two providers only (and any AI app you choose to use with it)')
  expect(document.body).toHaveTextContent('whether your tracker shows as a board or a list')
})

it('says where a question goes while it is on', async () => {
  open(true)
  expect(await screen.findByRole('heading', { name: 'Ask Kazi Hakika (the chat)' })).toBeInTheDocument()
  expect(document.body).toHaveTextContent('two providers only (and, if you use them, the chat’s AI services and any AI app you choose to use with it)')
  expect(document.body).toHaveTextContent('The chat keeps more there, if you use it (see below).')
  expect(document.body).toHaveTextContent('straight to that service and the AI company it uses')
})

it('speaks of free answers and the fingerprint only once the site has its key', () => {
  const { rerender } = render(<ChatPrivacy free={false} />)
  expect(document.body).not.toHaveTextContent(/free|fingerprint/i)
  rerender(<ChatPrivacy free />)
  expect(document.body).toHaveTextContent('may learn from (train on) your question')
  expect(document.body).toHaveTextContent('a fingerprint of your device')
  expect(document.body).toHaveTextContent('may bring it back if you reopen the tab')
})

it("speaks of the chat on the tracker only while that one is on, and changes nothing else until then", () => {
  const { rerender } = render(<ChatPrivacy free />)
  expect(document.body).not.toHaveTextContent(/your tracker|of Kazi Hakika/)
  expect(document.body).toHaveTextContent("and the chat can't read your Kazi Hakika account.")
  expect(document.body).toHaveTextContent('until you press New chat, sign out in the chat or close the tab.')
  expect(document.body).toHaveTextContent('on a shared computer, sign out there.')
  rerender(<ChatPrivacy free tracker />)
  expect(document.body).toHaveTextContent("and this chat can't read your Kazi Hakika account.")
  expect(document.body).toHaveTextContent('until you press New chat, sign out in the chat or of Kazi Hakika, or close the tab.')
  expect(document.body).toHaveTextContent('until you sign out in the chat or of Kazi Hakika, even after you close the tab: on a shared computer, sign out when you are done.')
  expect(document.body).toHaveTextContent('and your private notes')
  expect(document.body).toHaveTextContent('It never uses the free answers')
})
