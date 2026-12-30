/** Which sign-in page a person came from or should go back to. */
export type SignInPortal = 'staff' | 'customer';

export const signInPath = (portal: SignInPortal) => (portal === 'staff' ? '/staff/login' : '/login');
