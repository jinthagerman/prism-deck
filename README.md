# Prism Deck

A Decky Loader plugin for creating, updating and modding Prism Launcher Minecraft instances from Game Mode.

- **Create** an instance with a name, a Minecraft version and an optional server address. It comes with Controlify
  (controller support) and performance mods. The default is the newest Minecraft version the controller mod supports.
- **Play** from the Steam library, where every Prism instance gets its own entry, or from the plugin.
- **Add mods** from Modrinth. Only mods that fit the instance are shown, and the mods they need come along.
- **Update** mods without changing the Minecraft version. Moving to a newer Minecraft is separate: it backs up worlds to
  `world-backups` in the instance folder (the last 3 are kept) and turns off mods that are not ready.

## Requirements

- Decky Loader 4 or newer
- Prism Launcher from Discover (Flatpak), opened once in Desktop Mode and signed in to a Microsoft account
- Prism's automatic Java download switched on (Settings > Java)

## Install

    npm install
    npm run package

Copy `out/prism-deck.zip` to the Deck. In Decky's settings turn on Developer mode, then use Developer > Install Plugin
from ZIP File.

## Good to know

- **The mod filter is not an age rating.** Modrinth has none. The filter matches keywords and hides little-used mods, so
  it can miss things and block harmless ones. Set a PIN so it cannot be switched off. The filter only covers this plugin:
  Desktop Mode and Prism itself are not restricted.
- **Deleting** an instance is only possible in Prism, because it deletes worlds. The next sync removes its library entry.
  Sync never touches library entries it did not create.
- **Find version** needs a direct address. Servers that are only reachable through a DNS SRV record can still be joined,
  but the version has to be picked by hand.
- Mods can only be managed on Fabric instances. Others still get a library entry.

## Development

`npm test` runs the backend against the live Modrinth, Mojang and Prism services. `npm run typecheck` checks the frontend.
