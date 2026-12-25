// Every limit and lifetime the sign-up code enforces. build.py reads this file
// to write the privacy page, so the page states the numbers the code uses.

export const CONFIRM_LINK_HOURS = 48;
export const PENDING_KEEP_DAYS = 7;

export const SIGNUP_IP_WINDOW_MINUTES = 10;
export const SIGNUP_IP_MAX = 5;
export const MAIL_PER_ADDRESS_WINDOW_HOURS = 24;
export const MAIL_PER_ADDRESS_MAX = 3;
export const SIGNUP_DAILY_MAX = 300;

export const CONTACT_IP_WINDOW_MINUTES = 60;
export const CONTACT_IP_MAX = 3;
export const OWNER_FAIL_WINDOW_MINUTES = 15;
export const OWNER_FAIL_MAX = 20;
export const RATE_KEEP_DAYS = 2;

export const MAX_BODY_CHARS = 10000;
export const MAX_EMAIL_CHARS = 254;
export const MAX_NAME_CHARS = 120;
export const MAX_MESSAGE_CHARS = 3000;
export const RECONFIRM_BATCH = 50;
