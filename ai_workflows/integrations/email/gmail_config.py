"""Every Gmail-specific setting in one place (design §8.9), so a paid provider can be swapped in later."""

SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587  # STARTTLS
IMAP_HOST = "imap.gmail.com"
IMAP_PORT = 993  # SSL
INBOX_FOLDER = "INBOX"
SPAM_FOLDER = "[Gmail]/Spam"
FETCH_WINDOW_DAYS = 7  # how far back each poll looks; duplicates are dropped by Message-ID
SEND_RETRIES = 3
SEND_BACKOFF_SECONDS = 2.0
REFERENCE_HEADER = "X-RFP-Ref"
