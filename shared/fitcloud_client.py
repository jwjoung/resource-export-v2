"""
Fitcloud API 클라이언트

Fitcloud API와 통신하여 AWS 계정 목록을 가져옵니다.
"""

import logging
import httpx
from typing import Any
from .config import settings

logger = logging.getLogger(__name__)


class FitcloudClient:
    """Fitcloud API 클라이언트"""
    
    def __init__(self, api_url: str = None, api_key: str = None):
        """
        FitcloudClient 초기화
        
        Args:
            api_url: Fitcloud API URL
            api_key: Fitcloud API Key
        """
        self.api_url = api_url or settings.FITCLOUD_API_URL
        self.api_key = api_key or settings.FITCLOUD_API_KEY
    
    def get_accounts(self) -> list[dict[str, Any]]:
        """
        Fitcloud API에서 전체 AWS 계정 목록을 가져옵니다.
        
        Returns:
            계정 목록
        """
        if not self.api_key:
            raise ValueError("FITCLOUD_API_KEY가 설정되지 않았습니다.")
        
        if not self.api_url:
            raise ValueError("FITCLOUD_API_URL이 설정되지 않았습니다.")
        
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        
        try:
            with httpx.Client(timeout=30.0) as client:
                response = client.get(
                    self.api_url,
                    headers=headers,
                )
                response.raise_for_status()
                data = response.json()
                
                # API 응답에서 body 배열 추출
                if data.get("header", {}).get("code") == 200:
                    accounts = data.get("body", [])
                    logger.info(f"Fetched {len(accounts)} accounts from Fitcloud API")
                    return accounts
                else:
                    error_msg = data.get('header', {}).get('message', 'Unknown error')
                    raise ValueError(f"Fitcloud API 오류: {error_msg}")
        except httpx.HTTPError as e:
            logger.error(f"Fitcloud API HTTP error: {str(e)}")
            raise
        except Exception as e:
            logger.error(f"Fitcloud API error: {str(e)}")
            raise
    
    def get_active_accounts(self) -> list[dict[str, Any]]:
        """
        활성화된 계정만 가져옵니다. (delete_flag == "0")
        
        Returns:
            활성 계정 목록
        """
        accounts = self.get_accounts()
        active_accounts = [
            acc for acc in accounts 
            if acc.get('delete_flag', '0') == '0' or acc.get('deleteFlag', '0') == '0'
        ]
        logger.info(f"Filtered {len(active_accounts)} active accounts")
        return active_accounts
    
    def format_account_for_slack(self, account: dict[str, Any]) -> dict[str, str]:
        """
        계정 정보를 Slack 옵션 형식으로 변환합니다.
        
        Args:
            account: 계정 정보
        
        Returns:
            Slack 옵션 형식 딕셔너리
        """
        account_id = account.get('account_id') or account.get('accountId', '')
        corp_name = account.get('corpName') or account.get('corp_name', '')
        account_name = account.get('account_name') or account.get('accountName', '')
        
        # display: {account_id} ({corpName})
        display_text = f"{account_id} ({corp_name})"
        
        # 75자 제한 (Slack 제한)
        if len(display_text) > 75:
            display_text = display_text[:72] + "..."
        
        return {
            "text": {
                "type": "plain_text",
                "text": display_text
            },
            "value": account_id
        }
    
    def get_accounts_as_option_groups(self, group_size: int = 100) -> list[dict]:
        """
        계정 목록을 Slack option_groups 형식으로 변환합니다.
        100개씩 그룹화하여 반환합니다.
        
        Args:
            group_size: 그룹당 옵션 수 (기본 100)
        
        Returns:
            Slack option_groups 형식 리스트
        """
        accounts = self.get_accounts()
        
        # 계정을 Slack 옵션 형식으로 변환
        options = [self.format_account_for_slack(acc) for acc in accounts]
        
        # 그룹화
        option_groups = []
        for i in range(0, len(options), group_size):
            group_options = options[i:i + group_size]
            group_num = (i // group_size) + 1
            total_groups = (len(options) + group_size - 1) // group_size
            
            option_groups.append({
                "label": {
                    "type": "plain_text",
                    "text": f"계정 목록 {group_num}/{total_groups} ({i+1}-{min(i+group_size, len(options))})"
                },
                "options": group_options
            })
        
        logger.info(f"Created {len(option_groups)} option groups")
        return option_groups


# 싱글톤 인스턴스
fitcloud_client = FitcloudClient()
