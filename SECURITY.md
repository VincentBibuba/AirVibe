# Security

## Reporting a vulnerability

Please do not open a public issue for a security problem, and do not send it by e-mail. Use GitHub's private
vulnerability reporting for this repository: Security > Report a vulnerability
(https://github.com/VincentBibuba/AirVibe/security/advisories/new). Say what you found, how to reproduce it, and which version
(`git rev-parse --short HEAD`) you tested. AirVibe is a personal project maintained on a best-effort basis; you will usually get an answer within 14 days.

## What AirVibe exposes

- The engine's API listens on 127.0.0.1 only, port 8770 by default, and every call except `GET /health` needs
  the per-install token in `api-token` (header `x-airvibe-token`). A program running as you can read that file;
  AirVibe does not defend against software already running under your account.
- AirVibe watches the keys you set (a system-wide key hook on Windows), types dictated text into the focused
  window, and starts coding agents that edit files and run commands in the folder you chose, with the
  permission mode you set (`auto` by default: the agent decides). See the safety note in the README.
- API keys come only from environment variables; AirVibe never writes them to its files.
- What leaves the computer: [PRIVACY.md](PRIVACY.md).

## Supported versions

The latest release and the latest `main` get fixes; older releases do not.
