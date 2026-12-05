import io
import json
from pathlib import Path

from PIL import Image
from matplotlib import pyplot as plt


def _crate_filename(name: str) -> str:
    if (
            not isinstance(name, str)
            or not name
            or name in {'.', '..'}
            or '/' in name
            or '\\' in name
    ):
        raise ValueError('crate names must be valid single-file names')
    return f'{name}.json'


def _load_nested_crate(data, base_path, crate_cache, loading):
    if isinstance(data, dict) and 'file' in data:
        if base_path is None:
            raise ValueError('base_path is required to resolve crate file references')
        filename = data['file']
        if (
                not isinstance(filename, str)
                or not filename
                or filename in {'.', '..'}
                or Path(filename).name != filename
                or '\\' in filename
                or not filename.endswith('.json')
        ):
            raise ValueError('crate file references must be simple file names')
        return Crate.load(
            Path(base_path) / filename,
            _cache=crate_cache,
            _loading=loading,
        )
    return Crate.from_json(
        data,
        base_path=base_path,
        _cache=crate_cache,
        _loading=loading,
    )


class JsonSerializable:
    @classmethod
    def to_json(cls) -> dict:
        raise NotImplementedError

    @classmethod
    def from_json(cls, data: dict):
        return cls(**data)


class Drop(JsonSerializable):
    def __init__(
            self, name: str = '', quantity: int = 0, required_by=None
    ):
        if not isinstance(quantity, int) or quantity < 0:
            raise ValueError('drop quantity must be a non-negative integer')
        self.name = name or 'Unnamed Drop'
        self.quantity = quantity
        self.required_by = list(required_by or [])

    def __str__(self) -> str:
        if self.quantity:
            return f"{self.name} x{self.quantity}"
        return 'Nothing'

    def to_json(self) -> dict:
        return {
            'name': self.name,
            'quantity': self.quantity,
            'required': self.required_by,
        }

    @classmethod
    def from_json(cls, data: dict):
        data = dict(data)
        data['required_by'] = data.pop('required', [])
        return cls(**data)


class ProbabilisedDrop(Drop):
    def __init__(
            self, probability, *args, nested_crate=None, requirements=None, **kwargs
    ):
        super().__init__(*args, **kwargs)
        self.probability = probability
        self.nested_crate = nested_crate
        self.requirements = list(requirements or [])

    @classmethod
    def from_drop(cls, drop: Drop, probability: float):
        return cls(
            probability,
            drop.name,
            drop.quantity,
            required_by=drop.required_by,
        )

    @classmethod
    def from_json(
            cls, data: dict, base_path=None, crate_cache=None, loading=None
    ):
        data = dict(data)
        data['required_by'] = data.pop('required', [])
        nested_crate_data = data.pop('nested_crate', None)
        requirements = data.get('requirements', [])
        if isinstance(requirements, dict):
            requirements = list(requirements)
        data['requirements'] = requirements
        if nested_crate_data is not None:
            data['nested_crate'] = _load_nested_crate(
                nested_crate_data, base_path, crate_cache, loading
            )
        return cls(**data)

    def to_json(self, nested_crate_reference=None) -> dict:
        data = {
            **super().to_json(),
            'probability': self.probability
        }
        if self.nested_crate is not None:
            data['nested_crate'] = (
                {'file': nested_crate_reference}
                if nested_crate_reference is not None
                else self.nested_crate.to_json()
            )
        if self.requirements:
            data['requirements'] = self.requirements
        return data


class DropGroup(ProbabilisedDrop):
    def __init__(
            self, probability, *args, cardinality: int, compensation: Drop, **kwargs
    ):
        super().__init__(probability, *args, **kwargs)
        if not isinstance(cardinality, int) or cardinality < 1:
            raise ValueError('group cardinality must be a positive integer')
        if not isinstance(compensation, Drop):
            raise TypeError('compensation must be a Drop')
        if not isinstance(compensation.quantity, int) or compensation.quantity < 1:
            raise ValueError('compensation quantity must be a positive integer')
        if compensation.name == self.name:
            raise ValueError('group compensation must have a different name')
        self.cardinality = cardinality
        self.compensation = compensation

    def to_json(self, nested_crate_reference=None) -> dict:
        return {
            **super().to_json(nested_crate_reference),
            'group': {
                'cardinality': self.cardinality,
                'compensation': self.compensation.to_json(),
            },
        }

    @classmethod
    def from_json(
            cls, data: dict, base_path=None, crate_cache=None, loading=None
    ):
        data = dict(data)
        group_data = data.pop('group')
        group_data['compensation'] = Drop.from_json(group_data['compensation'])
        data['required_by'] = data.pop('required', [])
        nested_crate_data = data.pop('nested_crate', None)
        data['requirements'] = data.get('requirements', [])
        if nested_crate_data is not None:
            data['nested_crate'] = _load_nested_crate(
                nested_crate_data, base_path, crate_cache, loading
            )
        return cls(**data, **group_data)


class DropTable(JsonSerializable):
    def __init__(self, name: str = 'Unnamed DropTable', pity=None, **drops):
        self.name = name
        self.drops = {
            name: ProbabilisedDrop(probability, name, quantity)
            for name, (quantity, probability) in drops.items()
        }
        for drop in self.drops.values():
            if not isinstance(drop.quantity, int) or drop.quantity < 0:
                raise ValueError('drop quantities must be non-negative integers')
        self.pity = dict(pity or {})
        for item, threshold in self.pity.items():
            if not isinstance(item, str) or not item:
                raise ValueError('pity target must be a non-empty item name')
            if not isinstance(threshold, int) or threshold < 1:
                raise ValueError('pity threshold must be a positive integer')

    def add_nested_crate(self, crate, probability: float, required=None):
        if not isinstance(crate, Crate):
            raise TypeError('crate must be a Crate')
        if not 0 <= probability <= 1:
            raise ValueError('probability must be between 0 and 1')
        if crate.name in self.drops:
            raise ValueError(f'A drop named {crate.name!r} already exists')
        required = list(required or [])
        if any(not isinstance(name, str) or not name for name in required):
            raise ValueError('required items must be non-empty strings')
        if len(required) != len(set(required)):
            raise ValueError('required items must be unique')
        drop = ProbabilisedDrop(
            probability,
            crate.name,
            quantity=1,
            nested_crate=crate,
            requirements=required,
        )
        self.drops[crate.name] = drop
        return drop

    def add_group(
            self,
            name: str,
            cardinality: int,
            probability: float,
            compensation: Drop,
            required=None,
    ):
        if not isinstance(name, str) or not name:
            raise ValueError('group name must be a non-empty string')
        if name in self.drops:
            raise ValueError(f'A drop named {name!r} already exists')
        if not 0 <= probability <= 1:
            raise ValueError('probability must be between 0 and 1')
        if not isinstance(compensation, Drop):
            raise TypeError('compensation must be a Drop')
        required = list(required or [])
        if any(not isinstance(item, str) or not item for item in required):
            raise ValueError('required items must be non-empty strings')
        if len(required) != len(set(required)):
            raise ValueError('required items must be unique')
        drop = DropGroup(
            probability,
            name,
            quantity=1,
            requirements=required,
            cardinality=cardinality,
            compensation=compensation,
        )
        self.drops[name] = drop
        return drop

    def __str__(self) -> str:
        return f'Table {self.name}'

    def plot(self, axis=None, *args, **kwargs):
        if axis is None:
            _, axis = plt.subplots(figsize=(10, 5))
        axis.bar(
            list(self.drops),
            [drop.probability for drop in self.drops.values()],
            *args,
            **kwargs,
        )
        axis.set_title(self.name)
        axis.set_xlabel('Drop')
        axis.set_ylabel('Probability')
        return axis.figure

    def plot_raw_data(self) -> dict:
        return {
            'type': 'bar',
            'title': self.name,
            'x_axis': {'label': 'Drop', 'type': 'category'},
            'y_axis': {
                'label': 'Probability',
                'type': 'number',
                'format': 'percentage',
                'min': 0,
                'max': 1,
            },
            'series': [{
                'name': self.name,
                'data': [
                    {'x': drop.name, 'y': drop.probability}
                    for drop in self.drops.values()
                ],
            }],
        }

    def to_json(self, required_by=None, crate_references=None) -> dict:
        if required_by is None:
            required_by = {}
            for drop in self.drops.values():
                if drop.nested_crate is not None:
                    for prerequisite in drop.requirements:
                        required_by.setdefault(prerequisite, []).append(drop.name)

        data = {
            'name': self.name,
            'drops': [
                {
                    **drop.to_json(
                        (crate_references or {}).get(id(drop.nested_crate))
                    ),
                    'required': required_by.get(drop.name, drop.required_by),
                }
                for drop in self.drops.values()
            ],
        }
        if self.pity:
            data['pity'] = self.pity
        return data

    @classmethod
    def from_json(
            cls, data: dict, base_path=None, crate_cache=None, loading=None
    ):
        table = cls(data['name'], pity=data.get('pity'))
        for drop_data in data['drops']:
            drop_type = DropGroup if 'group' in drop_data else ProbabilisedDrop
            drop = drop_type.from_json(
                drop_data, base_path, crate_cache, loading
            )
            table.drops[drop.name] = drop
        return table


class Crate(JsonSerializable):
    def __init__(self, name: str, *droptables, metadata=None):
        self.name = name
        self.droptables: list[DropTable] = droptables
        self.metadata = self._validate_metadata(metadata)
        for index, droptable in enumerate(self.droptables):
            droptable.name = f'{self.name} slot {index + 1}'

    @staticmethod
    def _validate_metadata(metadata):
        if metadata is None:
            return {}
        if not isinstance(metadata, dict):
            raise TypeError('crate metadata must be a dictionary')
        metadata = dict(metadata)
        if any(not isinstance(key, str) for key in metadata):
            raise ValueError('crate metadata keys must be strings')
        if 'data' in metadata:
            raise ValueError("'data' is reserved for crate data")
        return metadata

    def __str__(self) -> str:
        return f'Crate {self.name}'

    def probability(
            self, item: str, crate_number: int = 1, item_quantity: int = 1, owned=None
    ) -> float:
        return self._probability(item, set(), crate_number, item_quantity, owned)

    def probability_curve(
            self,
            item: str,
            item_quantity: int = 1,
            step: int = 1,
            window=(0, 50),
            stop_probability: float | None = 0.5,
            owned=None,
    ) -> list[tuple[int, float]]:
        if not isinstance(step, int) or step < 1:
            raise ValueError('step must be a positive integer')
        if (
                not isinstance(window, (tuple, list))
                or len(window) != 2
                or any(not isinstance(value, int) or value < 0 for value in window)
                or window[1] < window[0]
        ):
            raise ValueError('window must be a (start, end) pair of non-negative integers')
        if stop_probability is not None and (
                not isinstance(stop_probability, (int, float))
                or not 0 <= stop_probability <= 1
        ):
            raise ValueError('stop_probability must be between 0 and 1, or None')
        start, end = window
        points = list(range(start, end + 1, step))
        if not points or points[-1] != end:
            points.append(end)

        distribution, pity_rules, pity_indices, group_definitions = (
            self._initial_probability_state(item, item_quantity, owned)
        )
        curve = []
        current_openings = 0
        for crate_number in points:
            distribution = self._simulate_openings(
                self,
                crate_number - current_openings,
                distribution,
                item,
                set(),
                pity_rules,
                pity_indices,
                group_definitions,
            )
            current_openings = crate_number
            probability = sum(
                state_probability
                for (_, count, _), state_probability in distribution.items()
                if count >= item_quantity
            )
            curve.append((crate_number, probability))
            if (
                    stop_probability is not None
                    and probability >= stop_probability
            ):
                break
        return curve

    def _probability(
            self,
            item: str,
            ancestors: set,
            crate_number: int = 1,
            item_quantity: int = 1,
            owned=None,
    ) -> float:
        if not isinstance(crate_number, int) or crate_number < 0:
            raise ValueError('crate_number must be a non-negative integer')
        distribution, pity_rules, pity_indices, group_definitions = (
            self._initial_probability_state(item, item_quantity, owned)
        )
        distribution = self._simulate_openings(
            self,
            crate_number,
            distribution,
            item,
            ancestors,
            pity_rules,
            pity_indices,
            group_definitions,
        )
        return sum(
            probability
            for (inventory, count, pity_state), probability in distribution.items()
            if count >= item_quantity
        )

    def _initial_probability_state(self, item, item_quantity, owned):
        if not isinstance(item_quantity, int) or item_quantity < 1:
            raise ValueError('item_quantity must be a positive integer')
        if owned is None:
            owned = {}
        elif isinstance(owned, dict):
            if any(
                    not isinstance(count, int) or count < 0
                    for count in owned.values()
            ):
                raise ValueError('owned counts must be non-negative integers')
            if any(not isinstance(name, str) or not name for name in owned):
                raise ValueError('owned item names must be non-empty strings')
        else:
            try:
                owned = {name: 1 for name in owned}
            except TypeError as exc:
                raise TypeError('owned must be an iterable of item names') from exc
            if any(not isinstance(name, str) or not name for name in owned):
                raise ValueError('owned items must be non-empty strings')
        group_definitions = self._group_definitions(set())
        inventory = set()
        for name, quantity in owned.items():
            if name in group_definitions:
                cardinality, _ = group_definitions[name]
                if quantity > cardinality:
                    raise ValueError(
                        f'owned count for group {name!r} exceeds its cardinality'
                    )
                inventory.update(
                    self._group_item_token(name, index)
                    for index in range(quantity)
                )
            elif quantity:
                inventory.add(name)
        pity_rules = self._pity_rules(set())
        pity_indices = {
            (id(table), target): index
            for index, (table, target, threshold) in enumerate(pity_rules)
        }
        distribution = {
            (frozenset(inventory), 0, tuple(
                frozenset() for _ in pity_rules
            )): 1.0
        }
        return distribution, pity_rules, pity_indices, group_definitions

    def _pity_rules(self, ancestors: set) -> list:
        if id(self) in ancestors:
            raise ValueError('Nested crates must not contain cycles')
        ancestors = ancestors | {id(self)}
        rules = []
        seen = set()
        for droptable in self.droptables:
            for pity_target, threshold in droptable.pity.items():
                if pity_target not in droptable.drops:
                    raise ValueError(
                        f'pity target {pity_target!r} must be a drop '
                        f'in table {droptable.name!r}'
                    )
                rule_key = (id(droptable), pity_target)
                if rule_key not in seen:
                    rules.append((droptable, pity_target, threshold))
                    seen.add(rule_key)
            for drop in droptable.drops.values():
                if drop.nested_crate is not None:
                    for nested_rule in drop.nested_crate._pity_rules(ancestors):
                        nested_table, nested_target, _ = nested_rule
                        rule_key = (id(nested_table), nested_target)
                        if rule_key not in seen:
                            rules.append(nested_rule)
                            seen.add(rule_key)
        return rules

    def _group_definitions(self, ancestors: set) -> dict:
        if id(self) in ancestors:
            raise ValueError('Nested crates must not contain cycles')
        ancestors = ancestors | {id(self)}
        groups = {}
        for droptable in self.droptables:
            for drop in droptable.drops.values():
                if isinstance(drop, DropGroup):
                    definition = (drop.cardinality, drop.compensation)
                    existing = groups.get(drop.name)
                    if existing is not None and (
                            existing[0] != definition[0]
                            or existing[1].name != definition[1].name
                            or existing[1].quantity != definition[1].quantity
                    ):
                        raise ValueError(
                            f'Inconsistent definitions for group {drop.name!r}'
                        )
                    groups[drop.name] = definition
                if drop.nested_crate is not None:
                    nested_groups = drop.nested_crate._group_definitions(ancestors)
                    for name, definition in nested_groups.items():
                        existing = groups.get(name)
                        if existing is not None and (
                                existing[0] != definition[0]
                                or existing[1].name != definition[1].name
                                or existing[1].quantity != definition[1].quantity
                        ):
                            raise ValueError(
                                f'Inconsistent definitions for group {name!r}'
                            )
                        groups[name] = definition
        return groups

    @staticmethod
    def _group_item_token(group_name: str, index: int) -> str:
        return f'\x00group:{group_name}:{index}'

    @classmethod
    def _requirement_is_met(
            cls, requirement: str, inventory: set, group_definitions: dict
    ) -> bool:
        if requirement not in group_definitions:
            return requirement in inventory
        cardinality, _ = group_definitions[requirement]
        return all(
            cls._group_item_token(requirement, index) in inventory
            for index in range(cardinality)
        )

    @classmethod
    def _simulate_openings(
            cls,
            crate,
            openings: int,
            distribution: dict,
            item: str,
            ancestors: set,
            pity_rules: list,
            pity_indices: dict,
            group_definitions: dict,
    ) -> dict:
        if not isinstance(openings, int) or openings < 0:
            raise ValueError('crate opening count must be a non-negative integer')
        if id(crate) in ancestors:
            raise ValueError('Nested crates must not contain cycles')
        ancestors = ancestors | {id(crate)}
        for _ in range(openings):
            distribution = cls._simulate_one_opening(
                crate,
                distribution,
                item,
                ancestors,
                pity_rules,
                pity_indices,
                group_definitions,
            )
        return distribution

    @classmethod
    def _simulate_one_opening(
            cls,
            crate,
            distribution: dict,
            item: str,
            ancestors: set,
            pity_rules: list,
            pity_indices: dict,
            group_definitions: dict,
    ) -> dict:
        result = {}
        for (inventory, count, pity_state), state_probability in distribution.items():
            inventory = set(inventory)
            table_outcomes = [([], 1.0)]
            for droptable in crate.droptables:
                forced_drop = None
                for pity_target, pity_threshold in droptable.pity.items():
                    pity_index = pity_indices[(id(droptable), pity_target)]
                    if len(pity_state[pity_index]) >= pity_threshold:
                        candidate = droptable.drops[pity_target]
                        if all(
                                cls._requirement_is_met(
                                    prerequisite, inventory, group_definitions
                                )
                                for prerequisite in candidate.requirements
                        ):
                            forced_drop = candidate
                            break

                if forced_drop is not None:
                    table_options = [(forced_drop, 1.0)]
                else:
                    table_options = []
                    total_probability = 0.0
                    for drop in droptable.drops.values():
                        if any(
                                not cls._requirement_is_met(
                                    prerequisite, inventory, group_definitions
                                )
                                for prerequisite in drop.requirements
                        ):
                            continue
                        if not 0 <= drop.probability <= 1:
                            raise ValueError(
                                f'Invalid probability for drop {drop.name!r}'
                            )
                        total_probability += drop.probability
                        if drop.probability:
                            table_options.append((drop, drop.probability))

                    if total_probability > 1:
                        raise ValueError(
                            f'Drop probabilities in table {droptable.name!r} '
                            'produce a total probability greater than 1'
                        )
                    if total_probability < 1:
                        table_options.append((None, 1 - total_probability))

                table_outcomes = [
                    (drops + ([(droptable, drop)] if drop is not None else []),
                     probability * option_probability)
                    for drops, probability in table_outcomes
                    for drop, option_probability in table_options
                ]

            for table_drops, outcome_probability in table_outcomes:
                next_inventory = set(inventory)
                next_count = count
                nested_crates = []
                next_pity = list(pity_state)
                obtained = set()
                for droptable, drop in table_drops:
                    awarded_name = drop.name
                    awarded_quantity = drop.quantity
                    if isinstance(drop, DropGroup):
                        cardinality, compensation = group_definitions[drop.name]
                        next_group_item = next(
                            (
                                index for index in range(cardinality)
                                if cls._group_item_token(drop.name, index)
                                   not in next_inventory
                            ),
                            None,
                        )
                        if next_group_item is None:
                            awarded_name = compensation.name
                            awarded_quantity = compensation.quantity
                            next_inventory.add(awarded_name)
                        else:
                            next_inventory.add(
                                cls._group_item_token(drop.name, next_group_item)
                            )
                    elif awarded_quantity:
                        next_inventory.add(awarded_name)
                    obtained.add(drop.name)
                    if awarded_name == item:
                        next_count += awarded_quantity
                    if drop.nested_crate is not None:
                        nested_crates.append(drop.nested_crate)
                    for pity_target in droptable.pity:
                        pity_index = pity_indices[(id(droptable), pity_target)]
                        if drop.name == pity_target:
                            next_pity[pity_index] = frozenset()
                        else:
                            next_pity[pity_index] = (
                                    next_pity[pity_index] | {drop.name}
                            )

                for index, (pity_table, pity_target, _) in enumerate(pity_rules):
                    if pity_target in obtained:
                        next_pity[index] = frozenset()

                nested_distribution = {
                    (frozenset(next_inventory), next_count, tuple(next_pity)):
                        state_probability * outcome_probability
                }
                for nested_crate in nested_crates:
                    nested_distribution = cls._simulate_openings(
                        nested_crate,
                        1,
                        nested_distribution,
                        item,
                        ancestors,
                        pity_rules,
                        pity_indices,
                        group_definitions,
                    )
                for state, probability in nested_distribution.items():
                    result[state] = result.get(state, 0.0) + probability
        return result

    def plot_probability(
            self,
            item: str,
            item_quantity: int = 1,
            step: int = 1,
            window=(0, 50),
            stop_probability: float | None = 0.5,
            owned=None,
            axis=None,
    ):
        curve = self.probability_curve(
            item,
            item_quantity=item_quantity,
            step=step,
            window=window,
            stop_probability=stop_probability,
            owned=owned,
        )
        if axis is None:
            _, axis = plt.subplots(figsize=(10, 5))
        crate_counts, probabilities = zip(*curve)
        axis.plot(crate_counts, probabilities, marker='o')
        axis.set_title(f'Probability of obtaining {item_quantity} {item}')
        axis.set_xlabel('Number of crates opened')
        axis.set_ylabel('Probability')
        axis.set_ylim(0, 1)
        axis.yaxis.set_major_formatter(
            plt.FuncFormatter(lambda value, _: f'{value:.0%}')
        )
        axis.grid(True, alpha=0.3)
        return axis.figure

    def plot_raw_data(
            self,
            item=None,
            item_quantity: int = 1,
            step: int = 1,
            window=(0, 50),
            stop_probability: float | None = 0.5,
            owned=None,
    ) -> dict:
        if item is not None:
            points = self.probability_curve(
                item,
                item_quantity=item_quantity,
                step=step,
                window=window,
                stop_probability=stop_probability,
                owned=owned,
            )
            chart = {
                'type': 'line',
                'title': f'Probability of obtaining at least {item_quantity} {item}',
                'x_axis': {
                    'label': 'Number of crates opened',
                    'type': 'number',
                    'min': window[0],
                },
                'y_axis': {
                    'label': 'Probability',
                    'type': 'number',
                    'format': 'percentage',
                    'min': 0,
                    'max': 1,
                },
                'series': [{
                    'name': item,
                    'data': [
                        {'x': crate_number, 'y': probability}
                        for crate_number, probability in points
                    ],
                }],
            }
            if points:
                chart['x_axis']['max'] = points[-1][0]
            return chart

        if not self.droptables:
            raise ValueError('cannot plot a crate without drop tables')
        return {
            'type': 'multiple',
            'title': self.name,
            'charts': [
                droptable.plot_raw_data()
                for droptable in self.droptables
            ],
        }

    def plot(self, item=None, *args, **kwargs):
        if item is not None:
            return self.plot_probability(item, *args, **kwargs)
        if not self.droptables:
            raise ValueError('cannot plot a crate without drop tables')
        figure, axes = plt.subplots(
            1,
            len(self.droptables),
            figsize=(10, 5),
            squeeze=False,
        )
        for axis, droptable in zip(axes[0], self.droptables):
            droptable.plot(axis, *args, **kwargs)
        figure.tight_layout()
        return figure

    def as_image(self, item=None, *args, **kwargs) -> Image.Image:
        figure = self.plot(item, *args, **kwargs)
        try:
            with io.BytesIO() as buffer:
                figure.savefig(buffer, format='png')
                buffer.seek(0)
                return Image.open(buffer).convert('RGB')
        finally:
            plt.close(figure)

    def to_json(self) -> dict:
        required_by = {}
        for droptable in self.droptables:
            for drop in droptable.drops.values():
                if drop.nested_crate is not None:
                    for prerequisite in drop.requirements:
                        nested_crate_name = drop.nested_crate.name
                        required_names = required_by.setdefault(prerequisite, [])
                        if nested_crate_name not in required_names:
                            required_names.append(nested_crate_name)
        return {
            **self.metadata,
            'data': {
                'name': self.name,
                'droptables': [
                    droptable.to_json(required_by)
                    for droptable in self.droptables
                ],
            }
        }

    def save(self, directory='.', metadata=None):
        metadata_override = self._validate_metadata(metadata)

        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        saved = {}
        active = set()

        def write_crate(crate):
            crate_id = id(crate)
            if crate_id in active:
                raise ValueError('Nested crates must not contain cycles')

            filename = _crate_filename(crate.name)
            destination = directory / filename
            previous = saved.get(filename)
            if previous is not None:
                if previous != crate_id:
                    raise ValueError(
                        f'Multiple crates would be saved as {filename!r}'
                    )
                return filename

            saved[filename] = crate_id
            active.add(crate_id)
            try:
                droptables = []
                required_by = {}
                for table in crate.droptables:
                    for drop in table.drops.values():
                        if drop.nested_crate is not None:
                            for prerequisite in drop.requirements:
                                required_names = required_by.setdefault(
                                    prerequisite, []
                                )
                                if drop.nested_crate.name not in required_names:
                                    required_names.append(drop.nested_crate.name)
                for droptable in crate.droptables:
                    references = {}
                    for drop in droptable.drops.values():
                        if drop.nested_crate is not None:
                            child_filename = write_crate(drop.nested_crate)
                            references[id(drop.nested_crate)] = child_filename
                    droptables.append(
                        droptable.to_json(
                            required_by=required_by,
                            crate_references=references,
                        )
                    )
                data = {
                    **(
                        crate.metadata | metadata_override
                        if crate is self
                        else crate.metadata
                    ),
                    'data': {'name': crate.name, 'droptables': droptables},
                }
                with destination.open('w', encoding='utf-8') as file:
                    json.dump(data, file, indent=2)
            finally:
                active.remove(crate_id)
            return filename

        return directory / write_crate(self)

    @classmethod
    def load(cls, path, _cache=None, _loading=None):
        path = Path(path).resolve()
        cache = {} if _cache is None else _cache
        loading = set() if _loading is None else _loading
        if path in cache:
            return cache[path]
        if path in loading:
            raise ValueError('Nested crate files must not reference a cycle')
        loading.add(path)
        try:
            with path.open(encoding='utf-8') as file:
                data = json.load(file)
            crate = cls.from_json(
                data,
                base_path=path.parent,
                _cache=cache,
                _loading=loading,
            )
            cache[path] = crate
            return crate
        finally:
            loading.remove(path)

    @classmethod
    def load_metadata(cls, name: str, directory='.'):
        path = Path(directory) / _crate_filename(name)
        with path.open(encoding='utf-8') as file:
            data = json.load(file)
        if 'data' not in data:
            return {}
        return {
            key: value
            for key, value in data.items()
            if key != 'data'
        }

    @classmethod
    def from_json(
            cls, data: dict, base_path=None, _cache=None, _loading=None
    ):
        metadata = {}
        if 'data' in data:
            metadata = cls._validate_metadata(
                {key: value for key, value in data.items() if key != 'data'}
            )
            data = data['data']
        return cls(
            data['name'],
            *(
                DropTable.from_json(
                    droptable,
                    base_path=base_path,
                    crate_cache=_cache,
                    loading=_loading,
                )
                for droptable in data['droptables']
            ),
            metadata=metadata,
        )
