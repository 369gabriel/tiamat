# Tiamat

Tiamat is a keyboard-first terminal application that provides utility functions for the League of Legends client, inspired by [KbotExt](https://github.com/KebsCS/KBotExt/), by Kebs.

For questions, suggestions, support or feedback you can reach me on discord (gabrielgyaf) or join the [discord server](https://discord.gg/YKcHrU2tgJ).

The interface opens immediately, detects the League Client in the background, and shows module state with notifications for updates and errors.

![Tiamat menu interface](https://i.imgur.com/coZgPY9.png)

## ⚠️ Important Notice
Use at your own risk, as some features might violate Riot Games' Terms of Service.

## 🌟 Features

### Customization
* Icon Changer
  * Icon Changer (Icons 1-100)
  * Client Only (All Available Icons)
* Profile Background Changer
* Riot ID Changer

### Game Automation
* Auto Accept Match
* Ragequeue with selectable lobby type
* Autopick Champion
  * Optional fallback champion when the main pick is banned, taken, or unavailable
* Autoban Champion
* Auto Role Swap: asks teammates in your preferred roles to swap during champion select

### Utility
* Multi-Search
* Restart Client UX
* Kill League: closes the League Client, the game and the Riot Client
* Start League: launches League, closing the running League and Riot Client first if needed
* Disconnect from chat (toggle offline)

## 🚀 Installation

### Releases

You can find the most recent release [here](https://github.com/369gabriel/tiamat/releases).

### Prerequisites
- Python 3.10 or higher
- League of Legends client installed
- Git (for cloning the repository)

### Quick Start
1. Clone this repository:
```bash
git clone https://github.com/gyaaf/tiamat.git
```

2. Navigate to the project directory:
```bash
cd tiamat
```

3. Install required dependencies:
```bash
uv sync
```

4. Run the application:
```bash
uv run python tiamat/main.py
```

Run tests with:
```bash
uv run pytest
```

## 💡 Usage

### First Time Setup
1. Start Tiamat.
2. Launch the League of Legends client before or after Tiamat.
3. Select a module with the arrow keys, mouse, or its number shortcut.

### Keyboard Shortcuts

| Key | Action |
| --- | --- |
| `Up` / `Down` or `j` / `k` | Navigate modules |
| `Left` / `Right` or `h` / `l` | Switch columns when the menu shows two |
| `Enter` | Open or run the selected module |
| `Space` | Turn the selected automation on with its saved settings, or off |
| `c` | Collapse or expand the current section |
| `/` | Search modules |
| `1` through `19`, then `Enter` | Open or run a module directly |
| `99`, then `Enter` or `q` | Exit |
| `Esc` | Close a form or confirmation |
| Left click | Open or run a module |
| Right click | Turn an automation on with its saved settings, or off |
| Click a section heading (`▾` / `▸`) | Collapse or expand the section |


### Module Guide

| Number | Category | Module |
| --- | --- | --- |
| `1` | Automation | Auto Accept |
| `2` | Automation | Instalock |
| `3` | Automation | AutoBan |
| `4` | Automation | Ragequeue |
| `5` | Automation | Auto Role Swap |
| `6` | Customization | Profile Icon |
| `7` | Customization | Client-Only Icon |
| `8` | Customization | Profile Background |
| `9` | Customization | Riot ID |
| `10` | Customization | Profile Badges |
| `11` | Customization | Status Message |
| `12` | Game Tools | Multi-Search |
| `13` | Game Tools | Restart Client UX |
| `14` | Game Tools | Kill League |
| `15` | Game Tools | Start League |
| `16` | Social | Disconnect Chat |
| `17` | Social | Remove All Friends |
| `18` | Settings | Configuration |
| `19` | Settings | Help |

Configuration forms validate input inline. Destructive actions require confirmation before execution, and network work runs in the background so the interface remains responsive.

Ragequeue supports League queues plus TFT Normal, Ranked, Hyper Roll, and Double Up.

Configuration supports Porofessor, OP.GG, and U.GG for Multi-Search, plus independent `0-2s` delays for Auto Accept, Instalock, and AutoBan, and the Auto Role Swap retry delay. The footer with the key hints can be hidden there too; press `?` to see the keys at any time.

Auto Role Swap takes a primary role and an optional secondary role. In champion select it asks the teammate in your primary role to swap, then the one in your secondary role if that request is declined or goes unanswered. It never asks for a role you like less than your current one, does nothing when you already have your primary role, and accepts incoming swaps that improve your role. In Configuration, set **Ask again if declined** under Auto Role Swap to a delay from 5 to 30 seconds to keep asking instead of stopping: every time that delay passes it asks for your primary role again, then for your secondary role in the time left, however quickly teammates answer. A request still unanswered when the delay ends is cancelled.

Instalock lets you select a main champion and an optional fallback. The fallback is disabled by default and can be cleared by selecting **Disabled**. If neither champion is available, Tiamat notifies you to pick manually.

## 🤝 Contributing
Contributions are welcome! Please feel free to submit a Pull Request.

1. Fork the repository
2. Create your feature branch (`git checkout -b feature/AmazingFeature`)
3. Commit your changes (`git commit -m 'Add some AmazingFeature'`)
4. Push to the branch (`git push origin feature/AmazingFeature`)
5. Open a Pull Request

## 📫 Support
If you have any questions, suggestions, or complaints:
- Create an [Issue](https://github.com/gyaaf/tiamat/issues)

## 🙏 Acknowledgments
* [KbotExt](https://github.com/KebsCS/KBotExt/) by Kebs for inspiration
* All contributors and users of Tiamat
