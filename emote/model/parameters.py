from __future__ import annotations

import math
from dataclasses import dataclass

from .base import ModelBase


@dataclass
class Parameter:
    """参数描述。"""
    id: str = ""
    type: int = 0
    value: float = 0.0
    max: float = 0.0
    min: float = 0.0
    default: float = 0.0


class ParameterMixin(ModelBase):
    def SetParameterValue(self, parameter_id: str, value: float, weight: float = 1.0) -> None:
        label = str(parameter_id)
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("parameter value must be finite")
        weight = min(1.0, max(0.0, float(weight)))
        self._weighted_parameters[label] = (number, weight)
        self._pose_dirty = True

    def AddParameterValue(self, parameter_id: str, value: float) -> None:
        label = str(parameter_id)
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("parameter value must be finite")
        self._parameter_offsets[label] = self._parameter_offsets.get(label, 0.0) + number
        self._pose_dirty = True

    def GetParameterCount(self) -> int:
        return len(self._parameter_table())

    def GetParameter(self, index: int) -> Parameter:
        return self._parameter_table()[int(index)]

    def GetParamCount(self) -> int:
        return self.GetParameterCount()

    def GetParamIds(self) -> list[str]:
        return [parameter.id for parameter in self._parameter_table()]

    def GetParamValueByIndex(self, index: int) -> float:
        return self.GetParameter(index).value

    def GetParamMaxByIndex(self, index: int) -> float:
        return self.GetParameter(index).max

    def GetParamMinByIndex(self, index: int) -> float:
        return self.GetParameter(index).min

    def GetParamDefaultByIndex(self, index: int) -> float:
        return self.GetParameter(index).default

    def GetParamValueById(self, parameter_id: str) -> float:
        parameter = self._find_parameter(str(parameter_id))
        return parameter.value if parameter is not None else 0.0

    def GetParamMaxById(self, parameter_id: str) -> float:
        parameter = self._find_parameter(str(parameter_id))
        return parameter.max if parameter is not None else 0.0

    def GetParamMinById(self, parameter_id: str) -> float:
        parameter = self._find_parameter(str(parameter_id))
        return parameter.min if parameter is not None else 0.0

    def GetParamDefaultById(self, parameter_id: str) -> float:
        parameter = self._find_parameter(str(parameter_id))
        return parameter.default if parameter is not None else 0.0

    def SetParamByIndex(self, index: int, value: float, weight: float = 1.0) -> None:
        self.SetParameterValue(self.GetParameter(index).id, value, weight)

    def SetParamById(self, parameter_id: str, value: float, weight: float = 1.0) -> None:
        self.SetParameterValue(parameter_id, value, weight)

    def AddParamByIndex(self, index: int, value: float) -> None:
        self.AddParameterValue(self.GetParameter(index).id, value)

    def AddParamById(self, parameter_id: str, value: float) -> None:
        self.AddParameterValue(parameter_id, value)

    def SetSaveParamByIndex(self, index: int, value: float, weight: float = 1.0) -> None:
        self.SetParamByIndex(index, value, weight)

    def SetSaveParamById(self, parameter_id: str, value: float, weight: float = 1.0) -> None:
        self.SetParamById(parameter_id, value, weight)

    def AddSaveParamByIndex(self, index: int, value: float) -> None:
        self.AddParamByIndex(index, value)

    def AddSaveParamById(self, parameter_id: str, value: float) -> None:
        self.AddParamById(parameter_id, value)

    def SaveParameters(self) -> None:
        self._saved_parameters = (
            dict(self._weighted_parameters),
            dict(self._parameter_offsets),
        )

    def LoadParameters(self) -> None:
        saved = self._saved_parameters
        if saved is None:
            return
        weighted, offsets = saved
        self._weighted_parameters = dict(weighted)
        self._parameter_offsets = dict(offsets)
        self._pose_dirty = True

    def ResetParameter(self, parameter_id: str) -> None:
        """清除指定参数的手工覆盖和偏移，不改变已保存的快照。

        :param parameter_id: 模型声明的原始参数 ID
        """
        label = str(parameter_id)
        self._weighted_parameters.pop(label, None)
        self._parameter_offsets.pop(label, None)
        self._pose_dirty = True

    def ResetAllParameters(self) -> None:
        self._weighted_parameters.clear()
        self._parameter_offsets.clear()
        self._pose_dirty = True

    def _find_parameter(self, parameter_id: str) -> Parameter | None:
        for parameter in self._parameter_table():
            if parameter.id == parameter_id:
                return parameter
        return None

    def _parameter_table(self) -> list[Parameter]:
        model = self._model
        if model is None:
            return []
        metadata = model.metadata
        info: dict[str, dict[str, float | None]] = {}
        order: list[str] = []
        for key in ("parameterList", "variableList"):
            values = metadata.get(key) if isinstance(metadata, dict) else None
            if not isinstance(values, list):
                continue
            for value in values:
                if not isinstance(value, dict) or not isinstance(value.get("label"), str):
                    continue
                label = value["label"]
                if label not in info:
                    info[label] = {"min": None, "max": None, "default": None}
                    order.append(label)
                frames = value.get("frameList")
                if not isinstance(frames, list):
                    continue
                for frame in frames:
                    if not isinstance(frame, dict):
                        continue
                    try:
                        number = float(frame.get("frame"))
                    except (TypeError, ValueError, OverflowError):
                        continue
                    if not math.isfinite(number):
                        continue
                    entry = info[label]
                    entry["min"] = number if entry["min"] is None else min(entry["min"], number)
                    entry["max"] = number if entry["max"] is None else max(entry["max"], number)
                    if entry["default"] is None or abs(number) < abs(entry["default"]):
                        entry["default"] = number
        effective = self._last_pose_parameters or {}
        result: list[Parameter] = []
        for label in order:
            entry = info[label]
            low = float(entry["min"] or 0.0)
            high = float(entry["max"] or 0.0)
            default = float(entry["default"] or 0.0)
            if label in effective:
                current = float(effective[label])
            else:
                current = default
                if label in self._weighted_parameters:
                    target, weight = self._weighted_parameters[label]
                    current = current * (1.0 - weight) + target * weight
                current += self._parameter_offsets.get(label, 0.0)
            result.append(Parameter(label, 0, current, high, low, default))
        return result
