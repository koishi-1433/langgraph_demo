"""命令行入口：建立 MCP 连接并运行一次工作流。"""
import asyncio

from config.settings import settings
from config.logging import get_logger
from app.mcp.adapter import get_mcp_adapter
from app.workflow.graph import TravelPlanWorkflow

logger = get_logger(__name__)


async def main():
    """运行一次工作流并输出结果。"""
    logger.info("=" * 60)
    logger.info(" 旅游助手智能体系统启动")
    logger.info(" MCP 客户端 + 工作流 全链路启动")
    logger.info("=" * 60)

    mcp_adapter = get_mcp_adapter()

    try:
        async with mcp_adapter:
            tools = await mcp_adapter.get_langgraph_tools()
            logger.info(f" 成功加载 {len(tools)} 个 MCP 工具")

            workflow = TravelPlanWorkflow()

            async with workflow:
                user_input = "到上海的路线"

                logger.info(f"🗣️ 用户输入: {user_input}")

                final_state = await workflow.run(user_input)
                logger.info("\n" + "=" * 60)
                logger.info(" 智能体回答:")
                logger.info(final_state.get("final_output", "未生成回答"))
                logger.info("=" * 60)

    except Exception as e:
        logger.error(f" 系统运行出错: {str(e)}", exc_info=True)


if __name__ == "__main__":
    asyncio.run(main())
