"""Bot 主配置读写路由。"""

import copy
import os

from fastapi import HTTPException
import tomlkit

from src.config.config_base import AttributeData
from src.webui.utils.toml_utils import _update_toml_doc, save_toml_with_format

from . import coerce_utils, common


# ===== 配置读取接口 =====


@common.router.get("/bot")
async def get_bot_config():
    """获取麦麦主程序配置"""
    try:
        config_path = os.path.join(common.resolve_attr("CONFIG_DIR"), "bot_config.toml")
        if not os.path.exists(config_path):
            raise HTTPException(status_code=404, detail="配置文件不存在")

        with open(config_path, "r", encoding="utf-8") as f:
            config_data = tomlkit.load(f)

        return {"success": True, "config": config_data}
    except HTTPException:
        raise
    except Exception as e:
        common.logger.error("读取配置文件失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"读取配置文件失败: {str(e)}") from e


# ===== 配置更新接口 =====


@common.router.post("/bot")
async def update_bot_config(config_data: common.ConfigBody):
    """更新麦麦主程序配置"""
    try:
        config_data = coerce_utils._coerce_config_numeric_values(config_data, common.Config)

        # 验证配置数据
        try:
            common.Config.from_dict(AttributeData(), copy.deepcopy(config_data))
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"配置数据验证失败: {str(e)}") from e

        # 保存配置文件（自动保留注释和格式）
        config_path = os.path.join(common.resolve_attr("CONFIG_DIR"), "bot_config.toml")
        save_toml_with_format(config_data, config_path)

        common.logger.info("麦麦主程序配置已更新")
        return {"success": True, "message": "配置已保存"}
    except HTTPException:
        raise
    except Exception as e:
        common.logger.error("保存配置文件失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"保存配置文件失败: {str(e)}") from e

# ===== 配置节更新接口 =====


@common.router.post("/bot/section/{section_name}")
async def update_bot_config_section(section_name: str, section_data: common.SectionBody):
    """更新麦麦主程序配置的指定节（保留注释和格式）"""
    try:
        # 读取现有配置
        config_path = os.path.join(common.resolve_attr("CONFIG_DIR"), "bot_config.toml")
        if not os.path.exists(config_path):
            raise HTTPException(status_code=404, detail="配置文件不存在")

        with open(config_path, "r", encoding="utf-8") as f:
            config_data = tomlkit.load(f)

        # 更新指定节
        if section_name not in config_data:
            raise HTTPException(status_code=404, detail=f"配置节 '{section_name}' 不存在")

        # 使用递归合并保留注释（对于字典类型）
        # 对于数组类型（如 platforms, aliases），直接替换
        if isinstance(section_data, list):
            # 列表直接替换
            config_data[section_name] = section_data
        elif isinstance(section_data, dict) and isinstance(config_data[section_name], dict):
            # 字典递归合并
            _update_toml_doc(config_data[section_name], section_data)
        else:
            # 其他类型直接替换
            config_data[section_name] = section_data

        # 验证完整配置
        try:
            plain_config_data = coerce_utils._coerce_config_numeric_values(coerce_utils._toml_to_plain_dict(config_data), common.Config)
            common.Config.from_dict(AttributeData(), copy.deepcopy(plain_config_data))
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"配置数据验证失败: {str(e)}") from e

        config_data = plain_config_data

        # 保存配置（格式化数组为多行，保留注释）
        save_toml_with_format(config_data, config_path)

        common.logger.info("配置节 '{section_name}' 已更新（保留注释）", section_name=section_name)
        return {"success": True, "message": f"配置节 '{section_name}' 已保存"}
    except HTTPException:
        raise
    except Exception as e:
        common.logger.error("更新配置节失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"更新配置节失败: {str(e)}") from e


# ===== 原始 TOML 文件操作接口 =====


@common.router.get("/bot/raw")
async def get_bot_config_raw():
    """获取麦麦主程序配置的原始 TOML 内容"""
    try:
        config_path = os.path.join(common.resolve_attr("CONFIG_DIR"), "bot_config.toml")
        if not os.path.exists(config_path):
            raise HTTPException(status_code=404, detail="配置文件不存在")

        with open(config_path, "r", encoding="utf-8") as f:
            raw_content = f.read()

        return {"success": True, "content": raw_content}
    except HTTPException:
        raise
    except Exception as e:
        common.logger.error("读取配置文件失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"读取配置文件失败: {str(e)}") from e


@common.router.post("/bot/raw")
async def update_bot_config_raw(raw_content: common.RawContentBody):
    """更新麦麦主程序配置（直接保存原始 TOML 内容，会先验证格式）"""
    try:
        # 验证 TOML 格式
        try:
            config_data = tomlkit.loads(raw_content)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"TOML 格式错误: {str(e)}") from e

        # 验证配置数据结构
        try:
            common.Config.from_dict(AttributeData(), coerce_utils._toml_to_plain_dict(config_data))
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"配置数据验证失败: {str(e)}") from e

        # 保存配置文件
        config_path = os.path.join(common.resolve_attr("CONFIG_DIR"), "bot_config.toml")
        with open(config_path, "w", encoding="utf-8") as f:
            f.write(raw_content)

        common.logger.info("麦麦主程序配置已更新（原始模式）")
        return {"success": True, "message": "配置已保存"}
    except HTTPException:
        raise
    except Exception as e:
        common.logger.error("保存配置文件失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"保存配置文件失败: {str(e)}") from e


@common.compat_router.get("/raw")
async def get_compat_bot_config_raw():
    """兼容旧版 /api/config/raw，读取主程序原始 TOML。"""
    return await get_bot_config_raw()


@common.compat_router.post("/raw")
async def update_compat_bot_config_raw(raw_content: common.RawContentBody):
    """兼容旧版 /api/config/raw，写入主程序原始 TOML。"""
    return await update_bot_config_raw(raw_content)

