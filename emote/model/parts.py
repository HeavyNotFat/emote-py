from __future__ import annotations

from .base import ModelBase


class PartMixin(ModelBase):
    def GetPartCount(self) -> int:
        """统计当前几何中已记录的部件。

        :returns: 非空部件 ID 去重后的数量
        """
        return len(self._part_ids)

    def GetPartId(self, index: int) -> str:
        """按索引获取当前几何中的部件 ID。

        :param index: 部件列表中的索引，支持负索引
        :returns: 该索引对应的部件 ID
        :raises IndexError: 索引超出部件列表范围
        """
        return self._part_ids[int(index)]

    def GetPartIds(self) -> list[str]:
        """按当前几何中的首次出现顺序列出部件 ID。

        :returns: 非空部件 ID 的去重列表副本
        """
        return list(self._part_ids)

    def SetPartOpacity(self, index: int, opacity: float) -> None:
        """设置部件不透明度系数，重建几何时与部件原有不透明度相乘。

        :param index: 部件列表中的非负索引
        :param opacity: 不透明度系数，限制在 ``[0.0, 1.0]`` 内
        :raises IndexError: 索引为负数或超出部件列表范围
        :raises ValueError: 不透明度系数的浮点表示无效
        """
        if not 0 <= index < len(self._part_ids):
            raise IndexError(index)
        self._part_opacity[self._part_ids[index]] = min(1.0, max(0.0, float(opacity)))
        self._pose_dirty = True

    def SetPartScreenColor(self, index: int, r: float, g: float, b: float, a: float) -> None:
        """记录部件的滤色颜色供兼容接口查询，不参与渲染或修改乘算颜色。

        :param index: 部件列表中的索引，支持负索引
        :param r: 红色分量，不限制范围
        :param g: 绿色分量，不限制范围
        :param b: 蓝色分量，不限制范围
        :param a: Alpha 分量，不限制范围
        :raises IndexError: 索引超出部件列表范围
        :raises ValueError: 颜色分量的浮点表示无效
        """
        part = self.GetPartId(index)
        multiply, _ = self._part_colors.get(part, ((1.0, 1.0, 1.0, 1.0), (1.0, 1.0, 1.0, 1.0)))
        self._part_colors[part] = (multiply, (float(r), float(g), float(b), float(a)))

    def GetPartScreenColor(self, index: int) -> list[float]:
        """读取部件为兼容接口记录的滤色颜色。

        :param index: 部件列表中的索引，支持负索引
        :returns: RGBA 分量的列表副本，未设置时为 ``[1.0, 1.0, 1.0, 1.0]``
        :raises IndexError: 索引超出部件列表范围
        """
        part = self.GetPartId(index)
        return list(self._part_colors.get(part, ((1.0,) * 4, (1.0,) * 4))[1])

    def SetPartMultiplyColor(self, index: int, r: float, g: float, b: float, a: float) -> None:
        """记录部件的乘算颜色供兼容接口查询，不参与渲染或修改滤色颜色。

        :param index: 部件列表中的索引，支持负索引
        :param r: 红色分量，不限制范围
        :param g: 绿色分量，不限制范围
        :param b: 蓝色分量，不限制范围
        :param a: Alpha 分量，不限制范围
        :raises IndexError: 索引超出部件列表范围
        :raises ValueError: 颜色分量的浮点表示无效
        """
        part = self.GetPartId(index)
        _, screen = self._part_colors.get(part, ((1.0, 1.0, 1.0, 1.0), (1.0, 1.0, 1.0, 1.0)))
        self._part_colors[part] = ((float(r), float(g), float(b), float(a)), screen)

    def GetPartMultiplyColor(self, index: int) -> list[float]:
        """读取部件为兼容接口记录的乘算颜色。

        :param index: 部件列表中的索引，支持负索引
        :returns: RGBA 分量的列表副本，未设置时为 ``[1.0, 1.0, 1.0, 1.0]``
        :raises IndexError: 索引超出部件列表范围
        """
        part = self.GetPartId(index)
        return list(self._part_colors.get(part, ((1.0,) * 4, (1.0,) * 4))[0])

    def GetDrawableIds(self) -> list[str]:
        """以当前部件 ID 列表作为可绘制对象 ID 的兼容结果。

        :returns: 当前部件的 ID 列表副本
        """
        return self.GetPartIds()

    def GetDrawableVertices(self, index: int) -> list[float]:
        """保留查询可绘制对象顶点的兼容入口，当前不提供顶点数据。

        :param index: 兼容签名保留的索引，当前忽略且不校验
        :returns: 空列表
        """
        return []

    def GetDrawableVertexCount(self, index: int) -> int:
        """保留查询可绘制对象顶点数量的兼容入口，当前不统计顶点。

        :param index: 兼容签名保留的索引，当前忽略且不校验
        :returns: 固定为 ``0``
        """
        return 0

    def GetDrawableVertexIndexCount(self, index: int) -> int:
        """保留查询可绘制对象顶点索引数量的兼容入口，当前不统计索引。

        :param index: 兼容签名保留的索引，当前忽略且不校验
        :returns: 固定为 ``0``
        """
        return 0

    def GetDrawableIndices(self, index: int) -> list[int]:
        """保留查询可绘制对象索引的兼容入口，当前不提供索引数据。

        :param index: 兼容签名保留的索引，当前忽略且不校验
        :returns: 空列表
        """
        return []

    def SetDrawableMultiplyColor(self, index: int, r: float, g: float, b: float, a: float) -> None:
        """保留设置可绘制对象乘算颜色的兼容入口；当前忽略所有参数且不改变颜色。

        :param index: 可绘制对象索引
        :param r: 红色分量
        :param g: 绿色分量
        :param b: 蓝色分量
        :param a: Alpha 分量
        """
        return None

    def SetDrawableScreenColor(self, index: int, r: float, g: float, b: float, a: float) -> None:
        """保留设置可绘制对象滤色颜色的兼容入口；当前忽略所有参数且不改变颜色。

        :param index: 可绘制对象索引
        :param r: 红色分量
        :param g: 绿色分量
        :param b: 蓝色分量
        :param a: Alpha 分量
        """
        return None
