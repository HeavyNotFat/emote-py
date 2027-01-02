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
        """设置指定参数的加权覆盖，替换之前的目标值和权重，但保留累加偏移。

        :param parameter_id: 参数 ID，不要求已在模型中声明
        :param value: 用于与姿态参数值混合的有限目标值
        :param weight: 混合权重，限制在 ``[0.0, 1.0]`` 内
        :raises ValueError: 目标值不是有限数值，或目标值、权重的浮点表示无效
        """
        label = str(parameter_id)
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("parameter value must be finite")
        weight = min(1.0, max(0.0, float(weight)))
        self._weighted_parameters[label] = (number, weight)
        self._pose_dirty = True

    def AddParameterValue(self, parameter_id: str, value: float) -> None:
        """为指定参数累加偏移，偏移在加权覆盖后应用。

        :param parameter_id: 参数 ID，不要求已在模型中声明
        :param value: 要累加的有限数值，可为负数
        :raises ValueError: 增量的浮点表示无效或增量不是有限数值
        """
        label = str(parameter_id)
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("parameter value must be finite")
        self._parameter_offsets[label] = self._parameter_offsets.get(label, 0.0) + number
        self._pose_dirty = True

    def GetParameterCount(self) -> int:
        """统计模型参数表中去重后的参数和变量。

        :returns: 参数表的条目数，未加载模型时为 ``0``
        """
        return len(self._parameter_table())

    def GetParameter(self, index: int) -> Parameter:
        """按索引获取一份参数描述，不修改模型的参数状态。

        :param index: 参数表中的索引，支持负索引
        :returns: 新建的参数描述，包含 ID、当前值、范围和默认值
        :raises IndexError: 索引超出参数表范围
        """
        return self._parameter_table()[int(index)]

    def GetParamCount(self) -> int:
        """通过兼容接口统计模型参数表中的条目。

        :returns: 去重后的参数和变量条目数，未加载模型时为 ``0``
        """
        return self.GetParameterCount()

    def GetParamIds(self) -> list[str]:
        """按参数表顺序列出模型参数和变量的 ID。

        :returns: 去重后的 ID 列表，未加载模型时为空列表
        """
        return [parameter.id for parameter in self._parameter_table()]

    def GetParamValueByIndex(self, index: int) -> float:
        """按索引读取参数当前值，不触发姿态重算。

        :param index: 参数表中的索引，支持负索引
        :returns: 最近一次姿态求值得到的值；无该值时根据默认值和手工调整计算
        :raises IndexError: 索引超出参数表范围
        """
        return self.GetParameter(index).value

    def GetParamMaxByIndex(self, index: int) -> float:
        """按索引读取参数的帧值上限。

        :param index: 参数表中的索引，支持负索引
        :returns: 最大的有限帧值，没有有效帧值时为 ``0.0``
        :raises IndexError: 索引超出参数表范围
        """
        return self.GetParameter(index).max

    def GetParamMinByIndex(self, index: int) -> float:
        """按索引读取参数的帧值下限。

        :param index: 参数表中的索引，支持负索引
        :returns: 最小的有限帧值，没有有效帧值时为 ``0.0``
        :raises IndexError: 索引超出参数表范围
        """
        return self.GetParameter(index).min

    def GetParamDefaultByIndex(self, index: int) -> float:
        """按索引读取参数的默认值。

        :param index: 参数表中的索引，支持负索引
        :returns: 最接近零的有限帧值，没有有效帧值时为 ``0.0``
        :raises IndexError: 索引超出参数表范围
        """
        return self.GetParameter(index).default

    def GetParamValueById(self, parameter_id: str) -> float:
        """按 ID 读取参数当前值，不触发姿态重算。

        :param parameter_id: 要查询的参数 ID
        :returns: 最近一次姿态求值得到的值；无该值时根据默认值和手工调整计算，找不到参数时为 ``0.0``
        """
        parameter = self._find_parameter(str(parameter_id))
        return parameter.value if parameter is not None else 0.0

    def GetParamMaxById(self, parameter_id: str) -> float:
        """按 ID 读取参数的帧值上限。

        :param parameter_id: 要查询的参数 ID
        :returns: 最大的有限帧值，找不到参数或没有有效帧值时为 ``0.0``
        """
        parameter = self._find_parameter(str(parameter_id))
        return parameter.max if parameter is not None else 0.0

    def GetParamMinById(self, parameter_id: str) -> float:
        """按 ID 读取参数的帧值下限。

        :param parameter_id: 要查询的参数 ID
        :returns: 最小的有限帧值，找不到参数或没有有效帧值时为 ``0.0``
        """
        parameter = self._find_parameter(str(parameter_id))
        return parameter.min if parameter is not None else 0.0

    def GetParamDefaultById(self, parameter_id: str) -> float:
        """按 ID 读取参数的默认值。

        :param parameter_id: 要查询的参数 ID
        :returns: 最接近零的有限帧值，找不到参数或没有有效帧值时为 ``0.0``
        """
        parameter = self._find_parameter(str(parameter_id))
        return parameter.default if parameter is not None else 0.0

    def SetParamByIndex(self, index: int, value: float, weight: float = 1.0) -> None:
        """按索引设置参数的加权覆盖，不清除已累加的偏移。

        :param index: 参数表中的索引，支持负索引
        :param value: 用于混合的有限目标值
        :param weight: 混合权重，限制在 ``[0.0, 1.0]`` 内
        :raises IndexError: 索引超出参数表范围
        :raises ValueError: 目标值不是有限数值，或目标值、权重的浮点表示无效
        """
        self.SetParameterValue(self.GetParameter(index).id, value, weight)

    def SetParamById(self, parameter_id: str, value: float, weight: float = 1.0) -> None:
        """按 ID 设置参数的加权覆盖，不清除已累加的偏移。

        :param parameter_id: 参数 ID，不要求已在模型中声明
        :param value: 用于混合的有限目标值
        :param weight: 混合权重，限制在 ``[0.0, 1.0]`` 内
        :raises ValueError: 目标值不是有限数值，或目标值、权重的浮点表示无效
        """
        self.SetParameterValue(parameter_id, value, weight)

    def AddParamByIndex(self, index: int, value: float) -> None:
        """按索引为参数累加加权覆盖之后应用的偏移。

        :param index: 参数表中的索引，支持负索引
        :param value: 要累加的有限数值，可为负数
        :raises IndexError: 索引超出参数表范围
        :raises ValueError: 增量的浮点表示无效或增量不是有限数值
        """
        self.AddParameterValue(self.GetParameter(index).id, value)

    def AddParamById(self, parameter_id: str, value: float) -> None:
        """按 ID 为参数累加加权覆盖之后应用的偏移。

        :param parameter_id: 参数 ID，不要求已在模型中声明
        :param value: 要累加的有限数值，可为负数
        :raises ValueError: 增量的浮点表示无效或增量不是有限数值
        """
        self.AddParameterValue(parameter_id, value)

    def SetSaveParamByIndex(self, index: int, value: float, weight: float = 1.0) -> None:
        """按索引设置加权覆盖的兼容入口，不保存参数快照。

        :param index: 参数表中的索引，支持负索引
        :param value: 用于混合的有限目标值
        :param weight: 混合权重，限制在 ``[0.0, 1.0]`` 内
        :raises IndexError: 索引超出参数表范围
        :raises ValueError: 目标值不是有限数值，或目标值、权重的浮点表示无效
        """
        self.SetParamByIndex(index, value, weight)

    def SetSaveParamById(self, parameter_id: str, value: float, weight: float = 1.0) -> None:
        """按 ID 设置加权覆盖的兼容入口，不保存参数快照。

        :param parameter_id: 参数 ID，不要求已在模型中声明
        :param value: 用于混合的有限目标值
        :param weight: 混合权重，限制在 ``[0.0, 1.0]`` 内
        :raises ValueError: 目标值不是有限数值，或目标值、权重的浮点表示无效
        """
        self.SetParamById(parameter_id, value, weight)

    def AddSaveParamByIndex(self, index: int, value: float) -> None:
        """按索引累加参数偏移的兼容入口，不保存参数快照。

        :param index: 参数表中的索引，支持负索引
        :param value: 要累加的有限数值，可为负数
        :raises IndexError: 索引超出参数表范围
        :raises ValueError: 增量的浮点表示无效或增量不是有限数值
        """
        self.AddParamByIndex(index, value)

    def AddSaveParamById(self, parameter_id: str, value: float) -> None:
        """按 ID 累加参数偏移的兼容入口，不保存参数快照。

        :param parameter_id: 参数 ID，不要求已在模型中声明
        :param value: 要累加的有限数值，可为负数
        :raises ValueError: 增量的浮点表示无效或增量不是有限数值
        """
        self.AddParamById(parameter_id, value)

    def SaveParameters(self) -> None:
        """在内存中保存当前加权覆盖和偏移，替换旧快照，不保存求值后的姿态。"""
        self._saved_parameters = (
            dict(self._weighted_parameters),
            dict(self._parameter_offsets),
        )

    def LoadParameters(self) -> None:
        """恢复快照中的加权覆盖和偏移供后续姿态求值；未保存过快照时不做任何操作。"""
        saved = self._saved_parameters
        if saved is None:
            return
        weighted, offsets = saved
        self._weighted_parameters = dict(weighted)
        self._parameter_offsets = dict(offsets)
        self._pose_dirty = True

    def ResetParameter(self, parameter_id: str) -> None:
        """清除指定参数的手工覆盖和偏移，不改变已保存的快照。

        :param parameter_id: 要清除手工调整的参数 ID，不要求已在模型中声明
        """
        label = str(parameter_id)
        self._weighted_parameters.pop(label, None)
        self._parameter_offsets.pop(label, None)
        self._pose_dirty = True

    def ResetAllParameters(self) -> None:
        """清除全部参数的手工覆盖和偏移，不改变已保存的快照。"""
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
