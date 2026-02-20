"""
Session Manager

리소스 조회용 세션과 Bedrock API용 세션을 분리하여 관리합니다.
"""

import logging
import boto3
from typing import Optional
from dataclasses import dataclass

from .config import settings
from .cross_account_client import (
    CrossAccountClient, 
    AccountInfo, 
    AssumeRoleCredentials,
    cross_account_client
)

logger = logging.getLogger(__name__)


@dataclass
class SessionPair:
    """리소스 조회용/Bedrock용 세션 쌍"""
    resource_session: boto3.Session  # 대상 계정 리소스 조회용
    bedrock_session: boto3.Session   # Bedrock API 호출용 (본 계정)
    account_info: AccountInfo        # 대상 계정 정보


class SessionManager:
    """
    세션 매니저
    
    리소스 조회용 세션과 Bedrock API용 세션을 분리하여 관리합니다.
    - 리소스 조회: 대상 계정에 Assume Role하여 생성된 세션
    - Bedrock API: 본 계정(Lambda 실행 계정)의 기본 세션
    """
    
    def __init__(self, region_name: str = 'ap-northeast-2'):
        self.region_name = region_name
        self.cross_account = cross_account_client
        self._bedrock_session = None
    
    @property
    def bedrock_session(self) -> boto3.Session:
        """
        Bedrock API용 세션을 반환합니다.
        본 계정(Lambda 실행 계정)의 기본 세션을 사용합니다.
        """
        if self._bedrock_session is None:
            self._bedrock_session = boto3.Session(region_name=self.region_name)
        return self._bedrock_session
    
    def get_bedrock_client(self, service_name: str = 'bedrock-runtime'):
        """
        Bedrock 클라이언트를 반환합니다.
        
        Args:
            service_name: 서비스 이름 ('bedrock' 또는 'bedrock-runtime')
        
        Returns:
            Bedrock 클라이언트
        """
        return self.bedrock_session.client(service_name, region_name=self.region_name)
    
    def create_session_for_account(
        self, 
        account_id: str,
        session_name: str = 'ResourceExportSession'
    ) -> SessionPair:
        """
        대상 계정에 대한 세션 쌍을 생성합니다.
        
        Args:
            account_id: 대상 AWS 계정 ID
            session_name: 세션 이름
        
        Returns:
            SessionPair (리소스 조회용 세션, Bedrock용 세션, 계정 정보)
        """
        logger.info(f"Creating session pair for account {account_id}")
        
        # 1. 계정 정보 조회
        account_info = self.cross_account.get_account_info(account_id)
        
        # 2. 대상 계정에 대한 Assume Role 체인 수행
        credentials = self.cross_account.assume_role_for_account(
            account_info=account_info,
            session_name=session_name
        )
        
        # 3. 리소스 조회용 세션 생성
        resource_session = boto3.Session(
            aws_access_key_id=credentials.access_key_id,
            aws_secret_access_key=credentials.secret_access_key,
            aws_session_token=credentials.session_token,
            region_name=self.region_name
        )
        
        logger.info(f"Session pair created for account {account_id}")
        
        return SessionPair(
            resource_session=resource_session,
            bedrock_session=self.bedrock_session,
            account_info=account_info
        )
    
    def get_resource_client(
        self, 
        session_pair: SessionPair, 
        service_name: str,
        region_name: Optional[str] = None
    ):
        """
        리소스 조회용 클라이언트를 반환합니다.
        
        Args:
            session_pair: 세션 쌍
            service_name: AWS 서비스 이름 (예: 'ec2', 's3')
            region_name: 리전 이름 (기본값: 초기화 시 설정한 리전)
        
        Returns:
            AWS 서비스 클라이언트
        """
        return session_pair.resource_session.client(
            service_name, 
            region_name=region_name or self.region_name
        )
    
    def get_resource_resource(
        self, 
        session_pair: SessionPair, 
        service_name: str,
        region_name: Optional[str] = None
    ):
        """
        리소스 조회용 boto3.resource를 반환합니다.
        
        Args:
            session_pair: 세션 쌍
            service_name: AWS 서비스 이름 (예: 'ec2', 's3')
            region_name: 리전 이름
        
        Returns:
            AWS 서비스 리소스
        """
        return session_pair.resource_session.resource(
            service_name, 
            region_name=region_name or self.region_name
        )


# 싱글톤 인스턴스
session_manager = SessionManager()
