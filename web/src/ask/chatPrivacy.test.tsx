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
  expect(document.body).toHaveTextContent('to stop password guessing, and')
})

it('says where a question goes while it is on', async () => {
  open(true)
  expect(await screen.findByRole('heading', { name: 'Ask Kazi Hakika (the chat)' })).toBeInTheDocument()
  expect(document.body).toHaveTextContent('any AI app, or AI account in the chat, you choose')
  expect(document.body).toHaveTextContent('The chat keeps more there, if you use it (see below).')
  expect(document.body).toHaveTextContent('straight to that service and the AI company it uses')
})

it('speaks of free answers and the fingerprint only once the site has its key', () => {
  const { rerender } = render(<ChatPrivacy free={false} />)
  expect(document.body).not.toHaveTextContent(/free|fingerprint/i)
  rerender(<ChatPrivacy free />)
  expect(document.body).toHaveTextContent('may learn from (train on) your question')
  expect(document.body).toHaveTextContent('a fingerprint of your device')
})
