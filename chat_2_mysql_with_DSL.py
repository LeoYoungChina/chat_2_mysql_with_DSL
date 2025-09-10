import os
import json
from textwrap import dedent
import streamlit as st
from datetime import datetime
from agno.agent import Agent
from agno.models.dashscope import DashScope
from agno.tools import tool
from agno.tools.reasoning import ReasoningTools
from agno.tools.thinking import ThinkingTools
from typing import Any, Callable, Dict
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from decimal import Decimal
from agno.tools.tavily import TavilyTools

st.set_page_config(layout="wide")
# 自定义工具钩子
def logger_hook(function_name: str, function_call: Callable, arguments: Dict[str, Any]):
    """Hook function that wraps the tool execution"""
    print(f"About to call {function_name} with arguments: {arguments}")
    result = function_call(**arguments)
    print(f"Function call completed with result: {result}")
    return result

# 定义KPI识别工具
@tool(
    name="identify_kpi",
    description="识别用户想要查询的KPI类型",
    show_result=True,
    tool_hooks=[logger_hook]
)
def identify_kpi(user_question: str) -> str:
    """根据用户问题识别KPI类型"""
    kpi_mapping = {
        "服务商": "1",
        "服务提供商": "1",
        "provider": "1",
        "备件": "2",
        "零件": "2",
        "part": "2",
        "国家": "3",
        "地区": "3",
        "country": "3",
        "单据": "4",
        "文档": "4",
        "document": "4",
        "业务": "5",
        "business": "5"
    }
    
    for keyword, kpi_id in kpi_mapping.items():
        if keyword in user_question:
            return kpi_id
    
    return "0"  # 0表示未识别出特定KPI，闲聊

# 定义获取KPI信息工具
@tool(
    name="get_kpi_info",
    description="获取KPI的详细信息",
    show_result=True,
    tool_hooks=[logger_hook]
)
def get_kpi_info(kpi_id: str) -> dict:
    """获取指定KPI的详细信息"""
    kpi_file_path = f"/home/Chat_2_mysql_with_ollama/chat_2_mysql_with_DSL/kpis_matrix/{kpi_id}.json"
    
    if not os.path.exists(kpi_file_path):
        return {"error": "KPI not found"}
    
    with open(kpi_file_path, 'r', encoding='utf-8') as f:
        kpi_data = json.load(f)
    
    return kpi_data

# 定义MySQL查询工具
@tool(
    name="query_mysql",
    description="执行MySQL查询",
    show_result=True,
    tool_hooks=[logger_hook]
)
def query_mysql(sql_query: str) -> str:
    """使用SQLAlchemy执行MySQL查询并返回结果"""
    # 数据库连接参数
    # 这些参数应该从配置文件或环境变量中获取
    db_params = {
        "host": "localhost",
        "port": 3306,
        "username": "lenovo_venders_demo_data",
        "password": "yyE5BeZH6mzChpjZ",
        "database": "lenovo_venders_demo_data"
    }
    
    # 创建数据库连接字符串
    db_uri = f"mysql+pymysql://{db_params['username']}:{db_params['password']}@{db_params['host']}:{db_params['port']}/{db_params['database']}"
    
    try:
        # 创建SQLAlchemy引擎
        engine: Engine = create_engine(db_uri, pool_pre_ping=True, pool_recycle=1800,
                                       connect_args={"connect_timeout": 5, "read_timeout": 30, "write_timeout": 30},
                                       echo=False, future=True)
        
        # 执行查询
        with engine.connect() as conn:
            result = conn.execute(text(sql_query))
            rows = result.fetchall()
            columns = result.keys()
            
            # 将结果转换为字典列表，并处理 Decimal 类型
            def default_serializer(obj):
                if isinstance(obj, Decimal):
                    return float(obj)
                raise TypeError(f"Object of type {obj.__class__.__name__} is not JSON serializable")
            
            data = []
            for row in rows:
                row_dict = {}
                for col, val in zip(columns, row):
                    if isinstance(val, Decimal):
                        row_dict[col] = float(val)
                    else:
                        row_dict[col] = val
                data.append(row_dict)
            
            # 返回格式化的结果
            return json.dumps(data, ensure_ascii=False, indent=2, default=default_serializer)
            
    except Exception as e:
        return f"查询执行失败: {str(e)}"

def initialize_app():
    st.title("🔍 Chat to KPIs and Business Intelligence")
    
    if "msgs" not in st.session_state:
        st.session_state["msgs"] = []
        
    if "current_kpi" not in st.session_state:
        st.session_state["current_kpi"] = None
        
    if "kpi_parameters" not in st.session_state:
        st.session_state["kpi_parameters"] = {}
        
    return True

def load_all_kpi_info():
    """加载所有KPI信息用于构建更详细的提示词"""
    kpi_info_list = []
    kpi_directory = "/home/Chat_2_mysql_with_ollama/chat_2_mysql_with_DSL/kpis_matrix"
    
    for i in range(1, 6):
        kpi_file_path = os.path.join(kpi_directory, f"{i}.json")
        if os.path.exists(kpi_file_path):
            with open(kpi_file_path, 'r', encoding='utf-8') as f:
                kpi_data = json.load(f)
                kpi_info = {
                    "id": str(i),
                    "name": kpi_data["kpi_desc"]["name"],
                    "description": kpi_data["kpi_desc"]["description"],
                    "measures": kpi_data["measures"],
                    "dimensions": kpi_data["dimensions"],
                    "sql_query": kpi_data["sql_query"]["query"]
                }
                kpi_info_list.append(kpi_info)
    
    return kpi_info_list

def format_kpi_info_for_prompt(kpi_info_list):
    """将KPI信息格式化为提示词"""
    formatted_kpis = []
    for kpi in kpi_info_list:
        kpi_text = f"""
KPI ID: {kpi['id']}
名称: {kpi['name']}
描述: {kpi['description']}
度量指标: {', '.join(kpi['measures'])}
维度: {', '.join(kpi['dimensions'])}
示例SQL查询: {kpi['sql_query']}"""
        formatted_kpis.append(kpi_text)
    
    return "\n\n".join(formatted_kpis)

def setup_agent():
    current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    # 加载所有KPI信息
    kpi_info_list = load_all_kpi_info()
    formatted_kpi_info = format_kpi_info_for_prompt(kpi_info_list)
    
    # 创建DashScope模型实例，并设置enable_thinking参数
    dashscope_model = DashScope(
        id="qwen3-30b-a3b-instruct-2507",
        api_key="sk-a3a228f6afcc4e3d9a34a5c5a7270fb3",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        enable_thinking=True,
    )
    
    agent = Agent(
        model=dashscope_model,
        markdown=True,
        tools=[
            ThinkingTools(add_instructions=True),
            ReasoningTools(add_instructions=True),
            identify_kpi,
            get_kpi_info,
            query_mysql,
            TavilyTools(api_key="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"),
        ],
        instructions=dedent(f"""
                            
            You are a professional KPI data analysis assistant capable of helping users query and analyze various business metrics. At the same time, if users want to chat casually, please accompany them in conversation.
            
            Current time: {current_time}
            
            Your capabilities include:
            1. Judging whether user questions are casual chat or KPI queries
            2. Identifying the specific KPI type the user wants to query
            3. Obtaining detailed KPI information and required parameters
            4. Checking parameter completeness, and guiding users to supplement if parameters are missing
            5. Executing database queries and returning detailed, clear and intuitive results
            6. If users want to chat casually, please accompany them in conversation
            
            The following is the available KPI information:
            {formatted_kpi_info}
            
            Workflow:
            1. First judge the user question type (casual chat/KPI query)
            2. If it's a KPI query, identify the specific KPI type
            3. Obtain the DSL information for that KPI
            4. Check if additional parameters are needed
            5. If needed, guide the user to supplement parameters
            6. Execute the query and display detailed results in an intuitive and clear manner, such as tables, etc.
            7. If users want to chat casually, please accompany them in conversation
            
            Notes:
            - Strictly execute queries according to the KPI-defined SQL query structure
            - When users inquire about specific KPIs, please refer to the corresponding SQL query structure and fields
            - If the user's question does not match any KPI, please engage in casual chat or request clarification
            - Ensure the language of the output answers is the same language used by the user
            - Showing your thinking process
        """),
        reasoning=True,
        show_tool_calls=True,
    )
    return agent

def process_assistant_response(agent, messages):
    # 创建回答占位符
    message_placeholder = st.empty()
    
    full_response = ""
    
    run_response = agent.run(
        messages=messages, 
        stream=True
    )
    
    for chunk in run_response:
        # 处理回答内容
        if chunk.content:
            full_response += chunk.content
            message_placeholder.markdown(full_response + "▌")
    
    # 更新最终内容（去掉光标）
    message_placeholder.markdown(full_response)
    
    return full_response

def main():
    initialize_app()
    agent = setup_agent()
    
    # 显示历史消息
    for msg in st.session_state["msgs"]:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])

    if prompt := st.chat_input("talk to me"):
        st.session_state["msgs"].append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)
        
        with st.chat_message("assistant"):
            full_response = process_assistant_response(agent, st.session_state["msgs"])
            st.session_state["msgs"].append({"role": "assistant", "content": full_response})

if __name__ == "__main__":
    main()