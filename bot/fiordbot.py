"""Entry point kept at its old path so the systemd unit does not change."""

from fiordland_bot.app import main

if __name__ == "__main__":
    main()
