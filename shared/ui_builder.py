"""
Slack UI 빌더

Slack Block Kit UI를 생성하는 유틸리티 모듈입니다.
"""

import logging
from typing import Optional

logger = logging.getLogger(__name__)


class UIBuilder:
    """Slack Block Kit UI 빌더"""
    
    # Action IDs
    ACTION_ACCOUNT_SELECT = "account_select"
    ACTION_DATE_RANGE_TOGGLE = "date_range_toggle"
    ACTION_SINCE_DATE = "since_date"
    ACTION_OUTPUT_FORMAT = "output_format"
    ACTION_SUBMIT = "submit_export"
    ACTION_OPEN_MODAL = "open_export_modal"
    
    # Callback IDs
    CALLBACK_EXPORT_MODAL = "export_modal"
    
    @classmethod
    def build_export_modal(cls, option_groups: list[dict]) -> dict:
        """
        리소스 내역 확인 모달을 생성합니다.
        
        Args:
            option_groups: 계정 옵션 그룹 리스트
        
        Returns:
            Slack Modal View 딕셔너리
        """
        return {
            "type": "modal",
            "callback_id": cls.CALLBACK_EXPORT_MODAL,
            "title": {
                "type": "plain_text",
                "text": "리소스 내역 확인"
            },
            "submit": {
                "type": "plain_text",
                "text": "추출하기"
            },
            "close": {
                "type": "plain_text",
                "text": "취소"
            },
            "blocks": cls._build_form_blocks(option_groups, use_external_select=True)
        }
    
    @classmethod
    def build_app_home_view(cls, option_groups: list[dict] = None) -> dict:
        """
        App Home 뷰를 생성합니다.
        
        Args:
            option_groups: 계정 옵션 그룹 리스트 (None이면 시작 버튼만 표시)
        
        Returns:
            Slack App Home View 딕셔너리
        """
        blocks = [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": "🔍 리소스 내역 확인",
                    "emoji": True
                }
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": "AWS 리소스 정보를 추출하고 관리할 수 있습니다.\n원하는 계정과 옵션을 선택하여 리소스 내역을 확인하세요."
                }
            },
            {
                "type": "divider"
            }
        ]
        
        if option_groups:
            # 직접 폼 표시 (static_select 사용)
            blocks.extend(cls._build_form_blocks(option_groups, use_external_select=False))
            blocks.append({
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {
                            "type": "plain_text",
                            "text": "📊 추출하기",
                            "emoji": True
                        },
                        "style": "primary",
                        "action_id": cls.ACTION_SUBMIT
                    }
                ]
            })
        else:
            # 시작 버튼만 표시 (모달 열기)
            blocks.append({
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": "아래 버튼을 클릭하여 리소스 추출을 시작하세요."
                },
                "accessory": {
                    "type": "button",
                    "text": {
                        "type": "plain_text",
                        "text": "🚀 시작하기",
                        "emoji": True
                    },
                    "style": "primary",
                    "action_id": cls.ACTION_OPEN_MODAL
                }
            })
        
        return {
            "type": "home",
            "blocks": blocks
        }
    
    @classmethod
    def _build_form_blocks(cls, option_groups: list[dict], use_external_select: bool = True) -> list[dict]:
        """
        폼 블록을 생성합니다.
        
        Args:
            option_groups: 계정 옵션 그룹 리스트
            use_external_select: external_select 사용 여부
        
        Returns:
            블록 리스트
        """
        blocks = []
        
        # 1. 대상 계정 선택
        if use_external_select:
            # Modal에서는 external_select 사용
            account_element = {
                "type": "external_select",
                "action_id": cls.ACTION_ACCOUNT_SELECT,
                "placeholder": {
                    "type": "plain_text",
                    "text": "계정을 검색하세요..."
                },
                "min_query_length": 0  # 0이면 열자마자 전체 목록 표시
            }
        else:
            # App Home에서는 static_select with option_groups 사용
            account_element = {
                "type": "static_select",
                "action_id": cls.ACTION_ACCOUNT_SELECT,
                "placeholder": {
                    "type": "plain_text",
                    "text": "계정을 선택하세요"
                },
                "option_groups": option_groups
            }
        
        blocks.append({
            "type": "input",
            "block_id": "account_block",
            "label": {
                "type": "plain_text",
                "text": "대상 계정"
            },
            "element": account_element
        })
        
        # 2. 특정 기간 이후 리소스 추출 여부 (Radio Buttons)
        blocks.append({
            "type": "input",
            "block_id": "date_range_block",
            "label": {
                "type": "plain_text",
                "text": "특정 기간 이후의 리소스를 추출할까요?"
            },
            "element": {
                "type": "radio_buttons",
                "action_id": cls.ACTION_DATE_RANGE_TOGGLE,
                "initial_option": {
                    "text": {
                        "type": "plain_text",
                        "text": "No - 전체 리소스 추출"
                    },
                    "value": "no"
                },
                "options": [
                    {
                        "text": {
                            "type": "plain_text",
                            "text": "Yes - 특정 날짜 이후만 추출"
                        },
                        "value": "yes"
                    },
                    {
                        "text": {
                            "type": "plain_text",
                            "text": "No - 전체 리소스 추출"
                        },
                        "value": "no"
                    }
                ]
            }
        })
        
        # 3. 기준 날짜 선택 (Yes 선택 시 입력 - 해당 날짜 00:00 KST ~ 현재)
        # Slack Modal에서는 조건부 표시가 어려우므로 optional로 설정
        blocks.append({
            "type": "input",
            "block_id": "since_date_block",
            "optional": True,
            "label": {
                "type": "plain_text",
                "text": "기준 날짜 (Yes 선택 시 입력)"
            },
            "hint": {
                "type": "plain_text",
                "text": "선택한 날짜 00:00(KST) 이후에 생성된 리소스만 추출됩니다."
            },
            "element": {
                "type": "datepicker",
                "action_id": cls.ACTION_SINCE_DATE,
                "placeholder": {
                    "type": "plain_text",
                    "text": "기준 날짜 선택"
                }
            }
        })
        
        # 4. 출력 포맷 선택
        blocks.append({
            "type": "input",
            "block_id": "format_block",
            "label": {
                "type": "plain_text",
                "text": "리소스 내역 출력 포맷"
            },
            "element": {
                "type": "static_select",
                "action_id": cls.ACTION_OUTPUT_FORMAT,
                "initial_option": {
                    "text": {
                        "type": "plain_text",
                        "text": "📊 Excel (xlsx)"
                    },
                    "value": "xlsx"
                },
                "options": [
                    {
                        "text": {
                            "type": "plain_text",
                            "text": "📊 Excel (xlsx)"
                        },
                        "value": "xlsx"
                    },
                    {
                        "text": {
                            "type": "plain_text",
                            "text": "📄 PDF"
                        },
                        "value": "pdf"
                    },
                    {
                        "text": {
                            "type": "plain_text",
                            "text": "📋 JSON"
                        },
                        "value": "json"
                    }
                ]
            }
        })
        
        return blocks
    
    @classmethod
    def build_external_select_options(cls, option_groups: list[dict], query: str = "") -> dict:
        """
        external_select에 대한 옵션 응답을 생성합니다.
        
        Args:
            option_groups: 전체 계정 옵션 그룹 리스트
            query: 검색 쿼리
        
        Returns:
            옵션 응답 딕셔너리
        """
        if not query:
            # 쿼리가 없으면 전체 옵션 그룹 반환
            return {"option_groups": option_groups}
        
        # 쿼리로 필터링
        query_lower = query.lower()
        filtered_options = []
        
        for group in option_groups:
            for option in group.get("options", []):
                text = option.get("text", {}).get("text", "").lower()
                value = option.get("value", "").lower()
                
                if query_lower in text or query_lower in value:
                    filtered_options.append(option)
        
        # 필터링된 옵션을 100개씩 그룹화
        if not filtered_options:
            return {"options": []}
        
        # 100개 제한 (Slack 제한)
        if len(filtered_options) <= 100:
            return {"options": filtered_options}
        
        # 100개 이상이면 option_groups로 반환
        result_groups = []
        for i in range(0, min(len(filtered_options), 1000), 100):  # 최대 1000개
            group_options = filtered_options[i:i + 100]
            group_num = (i // 100) + 1
            
            result_groups.append({
                "label": {
                    "type": "plain_text",
                    "text": f"검색 결과 {group_num}"
                },
                "options": group_options
            })
        
        return {"option_groups": result_groups}
    
    @classmethod
    def build_processing_message(cls) -> dict:
        """
        처리 중 메시지 블록을 생성합니다.
        
        Returns:
            메시지 블록 딕셔너리
        """
        return {
            "blocks": [
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": "⏳ *리소스 내역을 추출 중입니다...*\n잠시만 기다려주세요."
                    }
                }
            ]
        }
    
    @classmethod
    def build_success_message(cls, account_id: str, output_format: str) -> dict:
        """
        성공 메시지 블록을 생성합니다.
        
        Args:
            account_id: 계정 ID
            output_format: 출력 포맷
        
        Returns:
            메시지 블록 딕셔너리
        """
        format_emoji = {
            "xlsx": "📊",
            "pdf": "📄",
            "json": "📋"
        }.get(output_format, "📁")
        
        return {
            "blocks": [
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": f"✅ *리소스 내역 추출 완료*"
                    }
                },
                {
                    "type": "section",
                    "fields": [
                        {
                            "type": "mrkdwn",
                            "text": f"*계정 ID:*\n`{account_id}`"
                        },
                        {
                            "type": "mrkdwn",
                            "text": f"*출력 포맷:*\n{format_emoji} {output_format.upper()}"
                        }
                    ]
                }
            ]
        }
    
    @classmethod
    def build_error_message(cls, error: str) -> dict:
        """
        에러 메시지 블록을 생성합니다.
        
        Args:
            error: 에러 메시지
        
        Returns:
            메시지 블록 딕셔너리
        """
        return {
            "blocks": [
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": f"❌ *오류가 발생했습니다*\n```{error}```"
                    }
                }
            ]
        }
