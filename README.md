# 🛡️ Tracora — Local-First Penetration Testing Management Platform

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/React-18%2B-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![Platform](https://img.shields.io/badge/Platform-Kali%20%7C%20Ubuntu-557C94?logo=linux&logoColor=white)]()
[![Security](https://img.shields.io/badge/Bind-127.0.0.1%20Local--First-success)]()

**Tracora** is a local-first, AI-ready Penetration Testing Management Platform built for Kali Linux and Ubuntu. It solves the challenge of unstructured terminal logs and manual reporting bottlenecks by silently capturing terminal activity in real time, automatically classifying commands across penetration testing kill-chain phases, and presenting sanitized evidence in a live web dashboard.

> Developed under the **Digital Egypt Pioneers Initiative (DEPI) — Penetration Testing Track**.

---

## ✨ Key Features

- **Zero-Touch Hybrid Terminal Capture:** Combines lightweight shell hooks (`preexec`/`precmd` in `zsh`, `DEBUG` trap + `PROMPT_COMMAND` in `bash`) with a real-time **PTY Proxy** using private OSC escape markers to segment commands and outputs byte-for-byte without breaking interactive TUI apps (`vim`, `htop`, `less`).
- **Multi-Terminal Session Multiplexing:** Tracks multiple concurrent terminal tabs/windows (`term-1 · bash · pts/5`), supports attaching to pre-existing shells via `tracora attach`, and spools events to disk during temporary backend disconnects.
- **Modular YAML Kill-Chain Classifier:** Automatically categorizes activities into **Recon**, **Testing**, **Reporting**, or **Uncategorized** using customizable regex rules (`backend/app/classifier/rules/default.yaml`), with support for manual phase reassignment from the UI.
- **Privacy & Secret Redaction:** Stores raw evidence locally in SQLite while applying configurable regex redaction rules (passwords, tokens, API keys, emails) before serving data to the dashboard or external providers.
- **Security-Hardened Local Architecture:** Binds strictly to `127.0.0.1`, enforces separate `0600` authentication tokens for agent and dashboard WebSockets, validates Origin headers, sanitizes ANSI output without raw HTML injection (zero XSS), and prohibits command execution from the browser.

---

## 🏗️ System Architecture

```text
┌───────────────────────────┐
│   Terminal (Zsh / Bash)   │  <── Lightweight Shell Hooks (OSC Markers)
└─────────────┬─────────────┘
              │
┌─────────────▼─────────────┐
│   PTY Proxy & Segmenter   │  <── Strips Markers, Detects Alt-Screen (TUI)
└─────────────┬─────────────┘
              │ Unix Domain Socket (0600)
┌─────────────▼─────────────┐
│   Tracora Agent Daemon    │  <── Multiplexer + Disk Spool + Ack Tracking
└─────────────┬─────────────┘
              │ WebSocket (/ws/agent) — 127.0.0.1
┌─────────────▼─────────────┐
│      FastAPI Backend      │  <── Pydantic Validation + YAML Classifier
└──────┬─────────────┬──────┘
       │             │
┌──────▼──────┐ ┌────▼─────────────────────┐
│  SQLite DB  │ │  WebSocket (/ws/dashboard)│
│ (Raw Logs)  │ │  + Redaction Engine       │
└─────────────┘ └────┬─────────────────────┘
                     │
           ┌─────────▼─────────┐
           │ React Web Dashboard│  <── Kanban & Timeline Views + Safe ANSI
           └───────────────────┘
