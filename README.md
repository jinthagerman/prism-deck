# Prism Deck

A [Decky Loader](https://github.com/SteamDeckHomebrew/decky-loader) plugin that lets kids (or anyone) create, update and
mod Minecraft instances on a Steam Deck without leaving Game Mode. It works with
[Prism Launcher](https://prismlauncher.org) and adds each instance to the Steam library as its own game.

**[Try the interactive walkthrough](https://jinthagerman.github.io/prism-deck/)** to see how it works.

> **Status: early.** The backend is tested against the live Modrinth, Mojang and Prism services, and Prism 12 loads the
> instances it creates. The doodcraft part is new and not in a release yet. The Game Mode interface has not been tested on a real Steam Deck yet.

## Features

- **Create an instance** with a name, a Minecraft version and an optional server address. "Find version" asks the server
  what it runs and selects the matching version.
- **Controller-ready by default.** New instances use Fabric and come with the mods below. The default Minecraft version
  is the newest one the controller mod supports, which can be slightly behind the latest release.
- **Play from the Steam library.** Every Prism instance gets its own entry with its own artwork. There is a Play button
  in the plugin too.
- **Add mods from Modrinth.** Only mods that fit the instance are shown, and required dependencies are installed
  automatically.
- **Update safely.** Updating mods never changes the Minecraft version. Moving to a newer Minecraft is a separate step
  that backs up worlds first and turns off mods that are not ready.
- **Play together on your own server.** Optional: with [doodcraft](#doodcraft) at home, move a single-player world online,
  join the family's worlds, and copy one back.
- **Mod filter with a parent PIN.** See [the limits](#the-mod-filter) before relying on it.

### Default mods

| Mod | Purpose |
|---|---|
| [Controlify](https://modrinth.com/mod/controlify) | Controller support |
| [Sodium](https://modrinth.com/mod/sodium) | Faster rendering |
| [Lithium](https://modrinth.com/mod/lithium) | Faster game logic |
| [FerriteCore](https://modrinth.com/mod/ferrite-core) | Lower memory use |
| [ImmediatelyFast](https://modrinth.com/mod/immediatelyfast) | Faster interface and text rendering |
| [Entity Culling](https://modrinth.com/mod/entityculling) | Skips drawing things you cannot see |
| [Mod Menu](https://modrinth.com/mod/modmenu) | In-game mod settings |

Libraries these mods require, such as Fabric API, are added as well. Any default mod can be switched off when creating an
instance or later, including the controller mod.

That helps when a new Minecraft version is out before the mods are. Mods that are not ready are left out of a new
instance, or turned off when moving an existing one. Once they support that version, add the ones that were left out, or
press **Update** and switch the others back on.

## Requirements

- Decky Loader 4 or newer
- Prism Launcher installed from Discover (the Flatpak), opened once in Desktop Mode and signed in to a Microsoft account
  that owns Minecraft
- Automatic Java download switched on in Prism's Java settings

## Install

The plugin is not in the Decky store, because the store does not accept plugins written mostly with AI and this one was.
Install it from the ZIP file instead:

1. In Desktop Mode, download
   **[prism-deck.zip](https://github.com/jinthagerman/prism-deck/releases/latest/download/prism-deck.zip)**. Do not
   unpack it.
2. Back in Game Mode, open Decky's settings and turn on Developer mode.
3. In the Developer section, choose to install a plugin from a ZIP file and pick the download.

To stay in Game Mode, use the "install from URL" field in the same section with this address, which always points to the
newest version:

```
https://github.com/jinthagerman/prism-deck/releases/latest/download/prism-deck.zip
```

When the plugin loads, it adds a Steam library entry for every instance already in Prism.

## Update

The plugin checks GitHub for new versions when it starts and when you open it. If there is one, an **Update** button
appears at the top of the plugin. Decky then downloads it, verifies its checksum and installs it. Settings, the PIN and
library entries are kept.

## Good to know

### The mod filter

Modrinth has no age ratings, so **this is not an age rating**. The filter matches keywords and hides little-used mods. It
will miss some unsuitable mods and hide some harmless ones.

| Level | Tries to hide |
|---|---|
| Younger kids (default) | Adult content, gore, drugs, gambling, horror, guns, flashing effects, and mods under 50,000 downloads |
| Older kids | Adult content, gore, drugs, gambling, and mods under 5,000 downloads |
| Off | Nothing |

Set a PIN, or anyone can turn the filter off. It only covers this plugin: Prism and Desktop Mode are not restricted.

### Servers

- Everyone generally needs the same Minecraft version as the server.
- Mods that add blocks, items or mobs usually have to be on the server too. The default mods do not.
- "Find version" does not follow DNS SRV records. If it gets no answer, pick the version by hand.

### Worlds and deleting

- Moving to a newer Minecraft copies worlds to `world-backups` inside the instance folder. The last three backups are
  kept.
- Instances can only be deleted in Prism, because that deletes their worlds. The next sync removes the library entry.
  Sync never touches entries the plugin did not create.

### Doodcraft

Doodcraft is a self-hosted Minecraft server platform for families. If you run it at home, choose **Connect to doodcraft** in
the plugin, enter its address, pick who you are and type your doodcraft PIN. Each Steam account connects as one person.

- **Play** wakes a world and joins it. If this Deck has no matching instance yet, one is made first, including the whole
  modpack for worlds that need one.
- **Move to doodcraft** is in an instance's **Worlds** tab. It copies the world, and doodcraft installs the same mods on the
  server. Mods that are not on Modrinth can't go along; you are told which before anything is sent. Once the online world
  has started, the instance joins it. The copy on the Deck is never deleted, only marked "(moved)".
- **Copy to Deck** makes a separate instance with its own copy of the world. The two do not stay in sync.
- The connection only works on the home network, and is not encrypted unless doodcraft's address starts with `https://`.
  Joining worlds works from elsewhere if doodcraft is set up for that.
- The mod filter does not apply to mods that come with an online world.

### Other mod loaders

Forge, NeoForge, Quilt and vanilla instances get a library entry, but their mods cannot be managed here.

## Development

```sh
npm run typecheck   # check the frontend types
npm run build       # build dist/index.js
npm test            # backend tests, needs Python 3 and internet
npm run package     # build out/prism-deck.zip
```

To publish a release, run `npm version patch` (or `minor`) and then `git push --follow-tags`. GitHub Actions tests,
builds and publishes it, and installed copies will offer the update.

| Path | Contents |
|---|---|
| `src/` | Interface and Steam library sync (TypeScript, React) |
| `main.py` | Entry point Decky calls |
| `py_modules/prism_deck/` | Instances, mods, filter and server checks (Python standard library only) |
| `tests/` | Backend tests |
| `py_modules/prism_deck/cloud.py` | Doodcraft: signing in, joining, moving worlds |
| `docs/` | The walkthrough, served by GitHub Pages |

## License

[BSD 3-Clause](LICENSE). Not affiliated with Mojang, Microsoft, Valve, Modrinth or Prism Launcher.
