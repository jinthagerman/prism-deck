import asyncio
import functools

import decky
from prism_deck import UserError
from prism_deck.core import Core


def _call(name):
    cloud = name.startswith("cloud_")

    async def method(self, *args):
        try:
            action = getattr(self.core.cloud, name[len("cloud_"):]) if cloud else getattr(self.core, name)
            data = await asyncio.to_thread(functools.partial(action, *args))
            return {"ok": True, "data": data}
        except UserError as e:
            return {"ok": False, "error": str(e)}
        except Exception:
            decky.logger.exception("%s failed", name)
            return {"ok": False, "error": "Something went wrong. Details are in the plugin log."}

    method.__name__ = name
    return method


class Plugin:
    async def _main(self):
        self.loop = asyncio.get_running_loop()
        self.core = Core(decky.DECKY_USER_HOME, decky.DECKY_PLUGIN_SETTINGS_DIR, self._progress, decky.DECKY_PLUGIN_VERSION)

    async def _unload(self):
        pass

    def _progress(self, text):
        # Called from worker threads.
        asyncio.run_coroutine_threadsafe(decky.emit("progress", text), self.loop)


for _name in (
    "get_settings", "set_filter", "set_pin", "get_shortcuts", "set_shortcuts", "minecraft_versions", "default_mods",
    "check_server",
    "list_instances", "create", "list_mods", "search_mods", "add_mod", "remove_mod", "toggle_mod", "update",
    "upgrade_plan", "upgrade", "plugin_update", "list_worlds",
    "cloud_status", "cloud_find", "cloud_pair", "cloud_unpair", "cloud_me", "cloud_set_account", "cloud_list_worlds",
    "cloud_power", "cloud_wake", "cloud_get_instance", "cloud_plan", "cloud_cancel", "cloud_send", "cloud_moves",
    "cloud_bring_back",
):
    setattr(Plugin, _name, _call(_name))
