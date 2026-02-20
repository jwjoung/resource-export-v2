"""
AWS 클라이언트

AWS 서비스와의 통신을 담당하는 유틸리티 클래스입니다.
Assume Role 지원을 포함합니다.
"""

import logging
import boto3
from botocore.config import Config
from typing import Optional

logger = logging.getLogger(__name__)


class AWSClient:
    """AWS 클라이언트 - Assume Role 지원"""
    
    def __init__(
        self,
        role_arn: Optional[str] = None,
        external_id: Optional[str] = None,
        region_name: str = 'ap-northeast-2',
        session_name: str = 'ResourceExportSession'
    ):
        """
        AWSClient 초기화
        
        Args:
            role_arn: Assume할 Role ARN (없으면 기본 자격증명 사용)
            external_id: External ID (Role에서 요구하는 경우)
            region_name: AWS 리전
            session_name: 세션 이름
        """
        self.role_arn = role_arn
        self.external_id = external_id
        self.region_name = region_name
        self.session_name = session_name
        self._session = None
        self._credentials = None
    
    def _get_assumed_credentials(self) -> dict:
        """Assume Role을 수행하고 임시 자격증명을 반환합니다."""
        if self._credentials:
            return self._credentials
        
        sts_client = boto3.client('sts', region_name=self.region_name)
        
        assume_params = {
            'RoleArn': self.role_arn,
            'RoleSessionName': self.session_name,
            'DurationSeconds': 3600  # 1시간
        }
        
        if self.external_id:
            assume_params['ExternalId'] = self.external_id
        
        try:
            response = sts_client.assume_role(**assume_params)
            self._credentials = response['Credentials']
            logger.info(f"Successfully assumed role: {self.role_arn}")
            return self._credentials
        except Exception as e:
            logger.error(f"Failed to assume role: {str(e)}")
            raise
    
    def get_session(self) -> boto3.Session:
        """boto3 세션을 반환합니다."""
        if self._session:
            return self._session
        
        if self.role_arn:
            credentials = self._get_assumed_credentials()
            self._session = boto3.Session(
                aws_access_key_id=credentials['AccessKeyId'],
                aws_secret_access_key=credentials['SecretAccessKey'],
                aws_session_token=credentials['SessionToken'],
                region_name=self.region_name
            )
        else:
            self._session = boto3.Session(region_name=self.region_name)
        
        return self._session
    
    def get_client(self, service_name: str, **kwargs) -> any:
        """
        AWS 서비스 클라이언트를 반환합니다.
        
        Args:
            service_name: AWS 서비스 이름 (예: 'ec2', 's3', 'lambda')
            **kwargs: 추가 클라이언트 설정
        
        Returns:
            boto3 서비스 클라이언트
        """
        session = self.get_session()
        
        # 기본 설정
        config = Config(
            retries={'max_attempts': 3, 'mode': 'adaptive'},
            connect_timeout=5,
            read_timeout=30
        )
        
        return session.client(service_name, config=config, **kwargs)
    
    def get_resource(self, service_name: str, **kwargs) -> any:
        """
        AWS 서비스 리소스를 반환합니다.
        
        Args:
            service_name: AWS 서비스 이름 (예: 'ec2', 's3', 'dynamodb')
            **kwargs: 추가 리소스 설정
        
        Returns:
            boto3 서비스 리소스
        """
        session = self.get_session()
        return session.resource(service_name, **kwargs)
    
    def get_account_id(self) -> str:
        """현재 AWS 계정 ID를 반환합니다."""
        sts = self.get_client('sts')
        return sts.get_caller_identity()['Account']
    
    def list_regions(self, service_name: str = 'ec2') -> list:
        """
        사용 가능한 리전 목록을 반환합니다.
        
        Args:
            service_name: 서비스 이름
        
        Returns:
            리전 이름 리스트
        """
        session = self.get_session()
        return session.get_available_regions(service_name)
