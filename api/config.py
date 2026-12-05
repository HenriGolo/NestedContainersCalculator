import os
import sys

import dotenv


class Config:
    def __init__(self, envs):
        values = {
            **os.environ,
            **{
                k: v
                for env in envs
                for k, v in dotenv.dotenv_values(env).items()
            },
        }
        self.values = {k: v for k, v in values.items() if v is not None}
        _debug = self.values.get('DEBUG', '0')
        self.debug = bool(int(_debug) if _debug.isnumeric() else 0)

    def __getitem__(self, item):
        return self.values[item]

    def __contains__(self, item):
        return item in self.values

    def get(self, item, default=None) -> str:
        return self.values.get(item, default)

    def as_bool(self, item, default: bool = False) -> bool:
        get = self.get(item, '0')
        return bool(int(get) if get.isnumeric() else default)


env_args = list(filter(lambda a: a.startswith('env:'), sys.argv[1:]))
config = Config(env_args if len(env_args) > 1 else ['.env'])
