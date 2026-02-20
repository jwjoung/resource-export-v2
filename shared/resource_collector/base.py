"""
리소스 수집기 기본 클래스

모든 리소스 수집기의 기본 인터페이스를 정의합니다.
"""

import logging
from abc import ABC, abstractmethod
from typing import Any, Optional, Set
import boto3

logger = logging.getLogger(__name__)


class BaseResourceCollector(ABC):
    """리소스 수집기 기본 클래스"""
    
    # 서브클래스에서 정의해야 하는 속성
    SERVICE_NAME: str = ""  # 서비스 이름 (vpc, ec2 등)
    RESOURCE_TYPE: str = ""  # 리소스 타입 (vpc, subnet, ec2, sg 등)
    
    def __init__(
        self,
        session: boto3.Session,
        region: str,
        filter_resource_ids: Optional[Set[str]] = None
    ):
        """
        BaseResourceCollector 초기화
        
        Args:
            session: boto3 세션 (대상 계정에 Assume Role된 세션)
            region: AWS 리전
            filter_resource_ids: 수집할 리소스 ID 집합 (None이면 전체 수집)
        """
        self.session = session
        self.region = region
        self.filter_resource_ids = filter_resource_ids
        self._client = None
    
    @property
    def client(self):
        """AWS 서비스 클라이언트를 반환합니다."""
        if self._client is None:
            self._client = self.session.client(self.SERVICE_NAME, region_name=self.region)
        return self._client
    
    @abstractmethod
    def collect(self) -> list[dict[str, Any]]:
        """
        리소스를 수집합니다.
        
        Returns:
            수집된 리소스 목록
        """
        pass
    
    def get_name_tag(self, tags: list[dict] | None) -> str:
        """
        태그 목록에서 Name 태그 값을 추출합니다.
        
        Args:
            tags: 태그 목록
        
        Returns:
            Name 태그 값 (없으면 "-")
        """
        if not tags:
            return "-"
        
        for tag in tags:
            if tag.get('Key') == 'Name':
                return tag.get('Value', '-')
        
        return "-"
    
    def format_name_id(self, name: str, resource_id: str) -> str:
        """
        Name / ID 형식으로 포맷팅합니다.
        
        Args:
            name: 리소스 이름
            resource_id: 리소스 ID
        
        Returns:
            포맷된 문자열 (예: "my-vpc / vpc-123456")
        """
        return f"{name} / {resource_id}"
    
    def should_include_resource(self, resource_id: str) -> bool:
        """
        리소스를 수집 결과에 포함할지 확인합니다.
        
        Args:
            resource_id: 리소스 ID
        
        Returns:
            포함해야 하면 True
        """
        if self.filter_resource_ids is None:
            return True
        return resource_id in self.filter_resource_ids
