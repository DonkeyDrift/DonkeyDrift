import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import { LanguageProvider } from './i18n'
import { installInputModalityTracker } from './lib/inputModality'
import './index.css'
import './themes/theme-mus4.css'
import './themes/theme-light.css'

installInputModalityTracker()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <LanguageProvider>
      <App />
    </LanguageProvider>
  </StrictMode>,
)
