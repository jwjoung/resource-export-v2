"""
Slack API 클라이언트

Slack API와의 통신을 담당하는 유틸리티 클래스입니다.
"""

import logging
import requests
from typing import Optional

logger = logging.getLogger(__name__)


class SlackClient:
    """Slack API 클라이언트"""
    
    BASE_URL = 'https://slack.com/api'
    
    def __init__(self, bot_token: str):
        """
        SlackClient 초기화
        
        Args:
            bot_token: Slack Bot Token (xoxb-...)
        """
        self.bot_token = bot_token
        self.headers = {
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {bot_token}'
        }
    
    def post_message(
        self,
        channel: str,
        text: str,
        blocks: Optional[list] = None,
        thread_ts: Optional[str] = None
    ) -> dict:
        """
        채널에 메시지를 전송합니다.
        
        Args:
            channel: 채널 ID
            text: 메시지 텍스트
            blocks: Block Kit 블록 리스트
            thread_ts: 스레드 타임스탬프 (스레드 답글 시)
        
        Returns:
            Slack API 응답
        """
        payload = {
            'channel': channel,
            'text': text
        }
        
        if blocks:
            payload['blocks'] = blocks
        if thread_ts:
            payload['thread_ts'] = thread_ts
        
        return self._request('chat.postMessage', payload)
    
    def update_message(
        self,
        channel: str,
        ts: str,
        text: str,
        blocks: Optional[list] = None
    ) -> dict:
        """
        기존 메시지를 업데이트합니다.
        
        Args:
            channel: 채널 ID
            ts: 메시지 타임스탬프
            text: 새로운 메시지 텍스트
            blocks: Block Kit 블록 리스트
        
        Returns:
            Slack API 응답
        """
        payload = {
            'channel': channel,
            'ts': ts,
            'text': text
        }
        
        if blocks:
            payload['blocks'] = blocks
        
        return self._request('chat.update', payload)
    
    def open_modal(self, trigger_id: str, view: dict) -> dict:
        """
        모달을 엽니다.
        
        Args:
            trigger_id: 트리거 ID
            view: 모달 뷰 정의
        
        Returns:
            Slack API 응답
        """
        payload = {
            'trigger_id': trigger_id,
            'view': view
        }
        
        return self._request('views.open', payload)
    
    def update_modal(self, view_id: str, view: dict) -> dict:
        """
        모달을 업데이트합니다.
        
        Args:
            view_id: 뷰 ID
            view: 새로운 모달 뷰 정의
        
        Returns:
            Slack API 응답
        """
        payload = {
            'view_id': view_id,
            'view': view
        }
        
        return self._request('views.update', payload)
    
    def upload_file(
        self,
        channels: str,
        file_content: bytes,
        filename: str,
        title: Optional[str] = None,
        initial_comment: Optional[str] = None
    ) -> dict:
        """
        파일을 업로드합니다.
        
        Args:
            channels: 채널 ID (쉼표로 구분된 여러 채널 가능)
            file_content: 파일 바이너리 내용
            filename: 파일명
            title: 파일 제목
            initial_comment: 초기 코멘트
        
        Returns:
            Slack API 응답
        """
        # 파일 업로드는 multipart/form-data 사용
        files = {'file': (filename, file_content)}
        data = {'channels': channels}
        
        if title:
            data['title'] = title
        if initial_comment:
            data['initial_comment'] = initial_comment
        
        try:
            response = requests.post(
                f'{self.BASE_URL}/files.upload',
                headers={'Authorization': f'Bearer {self.bot_token}'},
                files=files,
                data=data
            )
            result = response.json()
            
            if not result.get('ok'):
                logger.error(f"Slack API error: {result.get('error')}")
            
            return result
        except Exception as e:
            logger.error(f"Failed to upload file: {str(e)}")
            return {'ok': False, 'error': str(e)}
    
    def respond_to_url(self, response_url: str, message: dict) -> bool:
        """
        response_url로 응답합니다.
        
        Args:
            response_url: Slack에서 제공한 response_url
            message: 응답 메시지
        
        Returns:
            성공 여부
        """
        try:
            response = requests.post(
                response_url,
                json=message,
                headers={'Content-Type': 'application/json'}
            )
            response.raise_for_status()
            return True
        except Exception as e:
            logger.error(f"Failed to respond to URL: {str(e)}")
            return False
    
    def _request(self, method: str, payload: dict) -> dict:
        """
        Slack API 요청을 수행합니다.
        
        Args:
            method: API 메서드명
            payload: 요청 페이로드
        
        Returns:
            API 응답
        """
        try:
            response = requests.post(
                f'{self.BASE_URL}/{method}',
                json=payload,
                headers=self.headers
            )
            result = response.json()
            
            if not result.get('ok'):
                logger.error(f"Slack API error ({method}): {result.get('error')}")
            
            return result
        except Exception as e:
            logger.error(f"Slack API request failed ({method}): {str(e)}")
            return {'ok': False, 'error': str(e)}
