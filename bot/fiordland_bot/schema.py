"""Every server setting, declared in one place. Importing this module registers them."""

from __future__ import annotations

from .events import DEFAULT_ENABLED
from .settings import Kind, define

# The built in ticket categories. Servers can change these from the config panel.
DEFAULT_TICKET_CATEGORIES = [
    {
        "id": "security",
        "label": "Security report",
        "description": "Report a vulnerability in Fiordland, privately.",
        "icon": "shield",
        "private": True,
        "roles": [],
        "questions": [
            {"id": "affected", "label": "What is affected", "placeholder": "Package and version, ISO date or URL", "style": "short", "required": True},
            {"id": "summary", "label": "What can an attacker do", "placeholder": "Describe the impact in a few sentences", "style": "long", "required": True},
            {"id": "steps", "label": "Steps to reproduce", "placeholder": "Commands, a proof of concept or a link", "style": "long", "required": True},
        ],
        "notice": "Do not post details anywhere public. Only the security team can see this ticket.",
    },
    {
        "id": "bug",
        "label": "Bug in a Fiordland tool",
        "description": "The installer, tawaki, crest or an ISO fails and you have already tried the docs.",
        "icon": "bug",
        "private": False,
        "roles": [],
        "questions": [
            {"id": "tool", "label": "Which tool", "placeholder": "rawaru, tawaki, crest, kereru, ISO, other", "style": "short", "required": True},
            {"id": "version", "label": "Version", "placeholder": "Output of fiordland --version or the ISO date", "style": "short", "required": True},
            {"id": "what", "label": "What happens", "placeholder": "What you did, what you expected and the exact error", "style": "long", "required": True},
        ],
        "notice": "Run `fiordland report` first and attach the file it writes. It removes your user and host names.",
    },
    {
        "id": "repo",
        "label": "Package or repo problem",
        "description": "A broken package, signing error, stale mirror or missing update in the Fiordland repo.",
        "icon": "package",
        "private": False,
        "roles": [],
        "questions": [
            {"id": "package", "label": "Package", "placeholder": "Package name and version", "style": "short", "required": True},
            {"id": "error", "label": "Error", "placeholder": "The exact pacman or tawaki output", "style": "long", "required": True},
        ],
        "notice": "",
    },
    {
        "id": "appeal",
        "label": "Appeal a moderation action",
        "description": "Ask staff to review a warning, timeout or ban.",
        "icon": "gavel",
        "private": True,
        "roles": [],
        "questions": [
            {"id": "case", "label": "Case number", "placeholder": "From the message we sent you, if you have it", "style": "short", "required": False},
            {"id": "why", "label": "Why should we review it", "placeholder": "Tell us what happened from your side", "style": "long", "required": True},
        ],
        "notice": "",
    },
    {
        "id": "business",
        "label": "Press and partnerships",
        "description": "Packaging, mirrors, sponsorship, interviews and collaboration.",
        "icon": "mail",
        "private": True,
        "roles": [],
        "questions": [
            {"id": "who", "label": "Who are you", "placeholder": "Name, project or outlet", "style": "short", "required": True},
            {"id": "what", "label": "What do you have in mind", "placeholder": "A short description", "style": "long", "required": True},
        ],
        "notice": "",
    },
]

# General
define("general.staff_roles", Kind.ROLES, [], "Staff roles", "Roles that count as moderators across the bot.", module="general")
define("general.admin_roles", Kind.ROLES, [], "Admin roles", "Roles that can open this panel besides people with Manage Server.", module="general")
define("general.dm_notices", Kind.BOOL, True, "Direct message notices", "Let the bot message members about cases and tickets.", module="general")
define("general.ephemeral_errors", Kind.BOOL, True, "Private errors", "Show command errors only to the person who ran the command.", module="general")

# Logging
define("log.channel.default", Kind.CHANNEL, None, "Default log channel", "Used for any category without its own channel.", module="logging")
for _category, _label in (
    ("moderation", "Moderation log channel"),
    ("message", "Message log channel"),
    ("member", "Member log channel"),
    ("server", "Server log channel"),
    ("voice", "Voice log channel"),
    ("ticket", "Ticket log channel"),
    ("automod", "Automod log channel"),
):
    define(f"log.channel.{_category}", Kind.CHANNEL, None, _label, "Leave empty to use the default channel.", module="logging")
define("log.events", Kind.EVENTS, DEFAULT_ENABLED, "Logged events", "Which events are written to the log.", module="logging")
define("log.ignore_channels", Kind.CHANNELS, [], "Ignored channels", "Nothing from these channels is logged.", module="logging")
define("log.ignore_roles", Kind.ROLES, [], "Ignored roles", "Members with these roles are not logged.", module="logging")
define("log.ignore_bots", Kind.BOOL, True, "Ignore bots", "Skip message and member events caused by bots.", module="logging")
define("log.show_content", Kind.BOOL, True, "Show message content", "Include the text of edited and deleted messages.", module="logging")

# Moderation
define("mod.dm_on_action", Kind.BOOL, True, "Notify members", "Send a direct message when someone is warned, timed out, kicked or banned.", module="moderation")
define("mod.require_reason", Kind.BOOL, False, "Require a reason", "Moderators must give a reason for every action.", module="moderation")
define("mod.appeal_text", Kind.TEXT, "Open an appeal ticket in the server if you think this was a mistake.", "Appeal text", "Added to notices sent to members.", module="moderation")
define("mod.delete_days", Kind.INT, 0, "Message days deleted on ban", "How many days of messages a ban removes by default.", module="moderation", minimum=0, maximum=7)
define("mod.default_timeout", Kind.DURATION, 3600, "Default timeout", "Used when a timeout is given no length, in seconds.", module="moderation", minimum=60, maximum=2419200)
define("mod.escalation", Kind.LONGTEXT, "3 timeout 1h\n5 timeout 1d\n7 ban", "Warning escalation", "One rule per line: warnings, action, length. Actions are timeout, kick and ban.", module="moderation")
define("mod.report_channel", Kind.CHANNEL, None, "Report channel", "Where reported messages go for review.", module="moderation")

# Automod
define("automod.enabled", Kind.BOOL, False, "Automod", "Master switch for every automod rule.", module="automod")
define("automod.action", Kind.CHOICE, "delete", "Action", "What happens when a rule triggers. Warn and timeout also delete the message.", module="automod", choices=("delete", "warn", "timeout"))
define("automod.timeout", Kind.DURATION, 600, "Timeout length", "Used by the timeout action, in seconds.", module="automod", minimum=60, maximum=2419200)
define("automod.spam", Kind.BOOL, True, "Message spam", "Too many messages in a short time.", module="automod")
define("automod.spam_count", Kind.INT, 6, "Spam messages", "Messages allowed inside the window.", module="automod", minimum=3, maximum=30)
define("automod.spam_window", Kind.INT, 8, "Spam window", "Seconds the spam count is measured over.", module="automod", minimum=2, maximum=60)
define("automod.duplicates", Kind.BOOL, True, "Repeated messages", "The same text posted again and again.", module="automod")
define("automod.invites", Kind.BOOL, True, "Discord invites", "Invite links to other servers.", module="automod")
define("automod.links", Kind.BOOL, False, "Links", "Any link that is not on the allowed list.", module="automod")
define("automod.allowed_domains", Kind.LONGTEXT, "fiordlandlinux.org\ngithub.com\narchlinux.org\naur.archlinux.org\nwiki.archlinux.org\nflathub.org\nkernel.org", "Allowed domains", "One per line. Subdomains are included.", module="automod")
define("automod.mentions", Kind.BOOL, True, "Mass mentions", "Too many users or roles pinged in one message.", module="automod")
define("automod.mention_limit", Kind.INT, 6, "Mention limit", "Mentions allowed in one message.", module="automod", minimum=2, maximum=50)
define("automod.caps", Kind.BOOL, False, "Capital letters", "Messages that are mostly capitals.", module="automod")
define("automod.caps_percent", Kind.INT, 70, "Capitals percent", "Share of letters that may be capitals.", module="automod", minimum=30, maximum=100)
define("automod.words", Kind.LONGTEXT, "", "Blocked words", "One per line. Matches whole words only.", module="automod")
define("automod.exempt_roles", Kind.ROLES, [], "Exempt roles", "Members with these roles are never checked.", module="automod")
define("automod.exempt_channels", Kind.CHANNELS, [], "Exempt channels", "Rules do not apply in these channels.", module="automod")
define("automod.raid", Kind.BOOL, True, "Raid alert", "Alert staff when many accounts join at once.", module="automod")
define("automod.raid_joins", Kind.INT, 8, "Raid joins", "New members inside the window that count as a raid.", module="automod", minimum=3, maximum=100)
define("automod.raid_window", Kind.INT, 30, "Raid window", "Seconds the join count is measured over.", module="automod", minimum=5, maximum=300)

# Welcome
define("welcome.enabled", Kind.BOOL, False, "Welcome messages", "Greet new members.", module="welcome")
define("welcome.channel", Kind.CHANNEL, None, "Welcome channel", "Where the welcome card is posted.", module="welcome")
define("welcome.message", Kind.TEXT, "Welcome to {server}, {user}. You are member {count}.", "Welcome text", "Placeholders: {user} {username} {server} {count}.", module="welcome")
define("welcome.image", Kind.BOOL, True, "Welcome image", "Attach a generated welcome card.", module="welcome")
define("welcome.rules_channel", Kind.CHANNEL, None, "Rules channel", "Linked on the welcome card.", module="welcome")
define("welcome.help_channel", Kind.CHANNEL, None, "Help channel", "Linked on the welcome card.", module="welcome")
define("welcome.dm", Kind.BOOL, False, "Welcome direct message", "Also message new members privately.", module="welcome")
define("welcome.dm_message", Kind.LONGTEXT, "Welcome to {server}. Read the rules first, then ask for help in the support channel.", "Direct message text", "Placeholders: {user} {username} {server} {count}.", module="welcome")
define("welcome.autoroles", Kind.ROLES, [], "Join roles", "Given to every new member.", module="welcome")
define("welcome.leave_enabled", Kind.BOOL, False, "Leave messages", "Post a short note when someone leaves.", module="welcome")
define("welcome.leave_channel", Kind.CHANNEL, None, "Leave channel", "Where leave notes go.", module="welcome")
define("welcome.leave_message", Kind.TEXT, "{username} left {server}.", "Leave text", "Placeholders: {username} {server} {count}.", module="welcome")
define("verify.enabled", Kind.BOOL, False, "Verification", "New members must press a button before they get access.", module="welcome")
define("verify.role", Kind.ROLE, None, "Verified role", "Given when a member verifies.", module="welcome")
define("verify.min_age_days", Kind.INT, 0, "Minimum account age", "Days an account must exist before it can verify.", module="welcome", minimum=0, maximum=365)

# Tickets
define("tickets.enabled", Kind.BOOL, False, "Tickets", "Let members open private tickets.", module="tickets")
define("tickets.category", Kind.CATEGORY, None, "Ticket category", "Channel category where tickets are created.", module="tickets")
define("tickets.staff_roles", Kind.ROLES, [], "Ticket staff", "Roles that can see and answer ordinary tickets.", module="tickets")
define("tickets.security_roles", Kind.ROLES, [], "Security team", "Roles that can see security and private tickets.", module="tickets")
define("tickets.max_open", Kind.INT, 2, "Open tickets per member", "A member cannot open more than this at once.", module="tickets", minimum=1, maximum=10)
define("tickets.cooldown", Kind.DURATION, 60, "Cooldown", "Seconds between tickets from one member.", module="tickets", minimum=0, maximum=3600)
define("tickets.auto_close_hours", Kind.INT, 0, "Close idle tickets", "Hours without a message before a ticket closes. 0 turns it off.", module="tickets", minimum=0, maximum=720)
define("tickets.transcripts", Kind.BOOL, True, "Transcripts", "Save a transcript when a ticket closes.", module="tickets")
define("tickets.dm_transcript", Kind.BOOL, False, "Send transcript to member", "Direct message the transcript to whoever opened the ticket. Never sent for private tickets.", module="tickets")
define("tickets.ask_rating", Kind.BOOL, False, "Ask for a rating", "Ask the member to rate the help after a ticket closes.", module="tickets")
define("tickets.name_format", Kind.TEXT, "{category}-{number}", "Channel name", "Placeholders: {category} {number} {user}.", module="tickets")
define("tickets.categories", Kind.JSON, DEFAULT_TICKET_CATEGORIES, "Ticket categories", "The types of ticket members can open.", module="tickets")

# Support threads
define("support.channel", Kind.CHANNEL, None, "Support channel", "Forum or text channel used for help threads.", module="support")
define("support.post_template", Kind.BOOL, True, "Post the help checklist", "Reply to new help threads with what to include.", module="support")
define("support.solved_tag", Kind.TEXT, "Solved", "Solved tag", "Forum tag added by /solved.", module="support")
define("support.remind_hours", Kind.INT, 0, "Remind idle threads", "Hours of silence before the thread is nudged. 0 turns it off.", module="support", minimum=0, maximum=168)

# Roles
define("roles.self_assign", Kind.ROLES, [], "Self assignable roles", "Roles members can pick from a role menu. Post one with /rolemenu post.", module="roles")

# Starboard
define("starboard.enabled", Kind.BOOL, False, "Starboard", "Pin popular messages to a channel.", module="starboard")
define("starboard.channel", Kind.CHANNEL, None, "Starboard channel", "Where starred messages are posted.", module="starboard")
define("starboard.threshold", Kind.INT, 4, "Stars needed", "Reactions required to reach the starboard.", module="starboard", minimum=1, maximum=50)
define("starboard.self_star", Kind.BOOL, False, "Count self stars", "Let authors star their own messages.", module="starboard")
define("starboard.ignore_channels", Kind.CHANNELS, [], "Ignored channels", "Messages here never reach the starboard.", module="starboard")

# Suggestions
define("suggestions.enabled", Kind.BOOL, False, "Suggestions", "Let members suggest changes and vote on them.", module="suggestions")
define("suggestions.channel", Kind.CHANNEL, None, "Suggestions channel", "Where suggestions are posted.", module="suggestions")
define("suggestions.anonymous", Kind.BOOL, False, "Anonymous", "Hide the author from other members.", module="suggestions")
define("suggestions.notify", Kind.BOOL, True, "Tell the author", "Message the author when staff decide.", module="suggestions")

# Releases and GitHub
define("releases.enabled", Kind.BOOL, True, "Release announcements", "Post new Fiordland releases.", module="github")
define("releases.channel", Kind.CHANNEL, None, "Release channel", "Defaults to a channel named announcements.", module="github")
define("releases.ping_role", Kind.ROLE, None, "Release ping", "Role mentioned with each release.", module="github")
define("github.autolink", Kind.BOOL, True, "Expand issue links", "Turn repo#123 into a summary card.", module="github")
define("github.repos", Kind.LONGTEXT, "Fiordland-Linux/fiordland\nFiordland-Linux/tawaki\nFiordland-Linux/rawaru", "Repositories", "One per line. The first is the default for bare #123.", module="github")

# Economy and games
define("sticky.delay", Kind.INT, 5, "Repost delay", "Seconds of quiet in a channel before a sticky message moves back to the bottom.", module="sticky", minimum=2, maximum=60)
define("economy.enabled", Kind.BOOL, True, "Economy", "Balances, daily rewards and games.", module="economy")
define("economy.currency", Kind.TEXT, "krill", "Currency name", "What the money is called.", module="economy")
define("economy.daily", Kind.INT, 500, "Daily reward", "Paid once a day, with a streak bonus.", module="economy", minimum=1, maximum=1000000)
define("economy.work_min", Kind.INT, 80, "Work pays at least", "Lowest payout of /work.", module="economy", minimum=1, maximum=100000)
define("economy.work_max", Kind.INT, 240, "Work pays at most", "Highest payout of /work.", module="economy", minimum=1, maximum=100000)
define("economy.gambling", Kind.BOOL, True, "Gambling games", "Coin flip, slots, roulette, dice and blackjack.", module="economy")
define("economy.max_bet", Kind.INT, 5000, "Largest bet", "No single bet can be larger than this.", module="economy", minimum=10, maximum=10000000)
define("economy.channels", Kind.CHANNELS, [], "Game channels", "If set, games only work in these channels.", module="economy")

MODULES: dict[str, tuple[str, str, str]] = {
    "general": ("General", "Staff roles and bot behaviour.", "settings"),
    "logging": ("Logging", "Where logs go and which events are written.", "history"),
    "moderation": ("Moderation", "Cases, notices and warning escalation.", "gavel"),
    "automod": ("Automod", "Spam, links, mentions and raid alerts.", "shield"),
    "welcome": ("Welcome", "Greetings, join roles and verification.", "user"),
    "tickets": ("Tickets", "Private tickets and security reports.", "ticket"),
    "support": ("Support threads", "Help threads and the checklist.", "message"),
    "roles": ("Roles", "Self assignable roles.", "role"),
    "starboard": ("Starboard", "Highlight popular messages.", "star"),
    "suggestions": ("Suggestions", "Member suggestions and voting.", "sparkle"),
    "economy": ("Economy and games", "Balances, daily rewards and games.", "star"),
    "sticky": ("Sticky messages", "Messages kept at the bottom of a channel.", "flag"),
    "github": ("Releases and GitHub", "Release posts and issue links.", "branch"),
}
