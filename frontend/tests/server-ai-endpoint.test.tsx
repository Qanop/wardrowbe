import { render, screen } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import { expect, it, vi } from 'vitest'
import { ServerAIEndpoint } from '@/components/server-ai-endpoint'
import settings from '@/messages/en/settings.json'

vi.unmock('next-intl')

it('shows the AI from the environment, filled in and locked', () => {
  render(
    <NextIntlClientProvider locale="en" messages={{ settings }}>
      <ServerAIEndpoint ai={{ host: 'laptop:11434', vision_model: 'eyes', text_model: 'words' }} />
    </NextIntlClientProvider>,
  )
  expect(screen.getByText('Set on the server')).toBeInTheDocument()
  for (const [label, value] of [
    ['URL', 'laptop:11434'],
    ['Vision Model', 'eyes'],
    ['Text Model', 'words'],
  ]) {
    expect(screen.getByLabelText(label)).toHaveValue(value)
    expect(screen.getByLabelText(label)).toBeDisabled()
  }
})
