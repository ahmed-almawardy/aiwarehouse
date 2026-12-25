/** What is wrong with a typed email or password: the message's key, '' when it is right (the API's own rules decide in the end). */
export const PASSWORD_MIN = 10

export const emailProblem = (email: string) => (!email.trim() ? 'invRequired' : /^[^\s@]+@[^\s@.]+(\.[^\s@.]+)+$/.test(email.trim()) ? '' : 'emailInvalid')
export const passwordProblem = (password: string) => (!password ? 'invRequired' : password.length < PASSWORD_MIN ? 'passwordShort' : '')
export const confirmationProblem = (confirmation: string, password: string) => (!confirmation ? 'invRequired' : confirmation !== password ? 'passwordsDiffer' : '')
