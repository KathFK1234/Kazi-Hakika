// The page an AI account's sign-in comes back to: hands the answer to the chat
// that asked for it and closes. Nothing else of the site is loaded here.
import { finishSignIn } from '@tensorpass/aiconnect/callback'

finishSignIn()
