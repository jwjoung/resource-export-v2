"""
CloudTrail 기반 리소스 필터

특정 날짜 이후 생성된 리소스를 CloudTrail 이벤트를 통해 필터링합니다.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Optional
from dataclasses import dataclass, field
import json
import boto3

logger = logging.getLogger(__name__)


@dataclass
class ResourceCreationEvent:
    """리소스 생성 이벤트"""
    resource_type: str
    resource_id: str
    resource_name: Optional[str] = None
    event_time: Optional[datetime] = None
    event_name: str = ""
    region: str = ""


# 리소스 타입별 생성 API 이벤트 매핑
RESOURCE_CREATE_EVENTS = {
    'vpc': ['CreateVpc'],
    'subnet': ['CreateSubnet'],
    'route': ['CreateRouteTable'],
    'ec2': ['RunInstances'],
    'elb': ['CreateLoadBalancer'],  # ELBv2 (ALB/NLB)
    # Security Group은 EC2/ELB에 연결된 것만 가져오므로 별도 처리 불필요
}


class CloudTrailFilter:
    """
    CloudTrail 기반 리소스 필터
    
    특정 날짜 이후에 생성된 리소스 ID를 CloudTrail 이벤트에서 추출합니다.
    """
    
    def __init__(
        self,
        session: boto3.Session,
        region: str,
        since_datetime: datetime
    ):
        """
        CloudTrailFilter 초기화
        
        Args:
            session: boto3 세션
            region: AWS 리전
            since_datetime: 기준 날짜/시간 (이 시간 이후 생성된 리소스만)
        """
        self.session = session
        self.region = region
        self.since_datetime = since_datetime
        self._client = None
        self._current_account_id = None
        
        # 리소스 타입별 생성된 리소스 ID 캐시
        self._created_resources: dict[str, set[str]] = {}
    
    @property
    def client(self):
        """CloudTrail 클라이언트를 반환합니다."""
        if self._client is None:
            self._client = self.session.client('cloudtrail', region_name=self.region)
        return self._client
    
    def _get_current_account_id(self) -> Optional[str]:
        """현재 세션의 AWS 계정 ID를 반환합니다."""
        if self._current_account_id is None:
            try:
                sts = self.session.client('sts', region_name=self.region)
                self._current_account_id = sts.get_caller_identity()['Account']
            except Exception as e:
                logger.warning(f"Could not get current account ID: {e}")
                return None
        return self._current_account_id
    
    def get_created_resource_ids(self, resource_type: str) -> set[str]:
        """
        특정 리소스 타입에 대해 since_datetime 이후 생성된 리소스 ID를 반환합니다.
        
        Args:
            resource_type: 리소스 타입 (vpc, subnet, route, ec2)
        
        Returns:
            생성된 리소스 ID 집합
        """
        # 캐시 확인
        if resource_type in self._created_resources:
            return self._created_resources[resource_type]
        
        event_names = RESOURCE_CREATE_EVENTS.get(resource_type, [])
        if not event_names:
            logger.warning(f"No create events defined for resource type: {resource_type}")
            return set()
        
        created_ids = set()
        
        for event_name in event_names:
            try:
                ids = self._lookup_create_events(event_name, resource_type)
                created_ids.update(ids)
            except Exception as e:
                logger.error(f"Error looking up {event_name} events: {str(e)}")
        
        # 캐시 저장
        self._created_resources[resource_type] = created_ids
        
        logger.info(f"Found {len(created_ids)} {resource_type} resources created since {self.since_datetime} in {self.region}")
        if created_ids:
            logger.debug(f"Resource IDs found: {created_ids}")
        
        return created_ids
    
    def _lookup_create_events(self, event_name: str, resource_type: str) -> set[str]:
        """
        CloudTrail에서 특정 생성 이벤트를 조회합니다.
        
        Args:
            event_name: CloudTrail 이벤트 이름
            resource_type: 리소스 타입
        
        Returns:
            생성된 리소스 ID 집합
        """
        resource_ids = set()
        
        # CloudTrail lookup_events 호출
        paginator = self.client.get_paginator('lookup_events')
        
        # UTC로 변환 (CloudTrail은 UTC 사용)
        start_time = self.since_datetime
        if start_time.tzinfo is None:
            start_time = start_time.replace(tzinfo=timezone.utc)
        
        try:
            page_iterator = paginator.paginate(
                LookupAttributes=[
                    {
                        'AttributeKey': 'EventName',
                        'AttributeValue': event_name
                    }
                ],
                StartTime=start_time,
                EndTime=datetime.now(timezone.utc)
            )
            
            for page in page_iterator:
                for event in page.get('Events', []):
                    # CloudTrail 이벤트 파싱
                    parsed_ids = self._parse_event(event, resource_type)
                    resource_ids.update(parsed_ids)
                    
        except Exception as e:
            logger.error(f"Error paginating CloudTrail events for {event_name}: {str(e)}")
        
        return resource_ids
    
    def _parse_event(self, event: dict, resource_type: str) -> set[str]:
        """
        CloudTrail 이벤트에서 리소스 ID를 추출합니다.
        
        Args:
            event: CloudTrail 이벤트
            resource_type: 리소스 타입
        
        Returns:
            리소스 ID 집합
        """
        resource_ids = set()
        
        try:
            # CloudTrailEvent는 JSON 문자열
            cloud_trail_event = json.loads(event.get('CloudTrailEvent', '{}'))
            
            # 에러가 있는 이벤트는 무시 (생성 실패)
            if cloud_trail_event.get('errorCode') or cloud_trail_event.get('errorMessage'):
                return resource_ids
            
            # 이벤트가 발생한 리전 확인 (현재 리전과 다르면 무시)
            event_region = cloud_trail_event.get('awsRegion', '')
            if event_region and event_region != self.region:
                logger.debug(f"Skipping event from different region: {event_region} (current: {self.region})")
                return resource_ids
            
            # 이벤트가 발생한 계정 확인 (다른 계정의 이벤트 무시 - Organization Trail 대응)
            event_account = cloud_trail_event.get('recipientAccountId', '')
            if event_account:
                current_account = self._get_current_account_id()
                if current_account and event_account != current_account:
                    logger.debug(f"Skipping event from different account: {event_account} (current: {current_account})")
                    return resource_ids
            
            # 응답 요소에서 리소스 ID 추출
            response_elements = cloud_trail_event.get('responseElements') or {}
            
            if resource_type == 'vpc':
                vpc = response_elements.get('vpc', {})
                vpc_id = vpc.get('vpcId')
                if vpc_id:
                    resource_ids.add(vpc_id)
                    
            elif resource_type == 'subnet':
                subnet = response_elements.get('subnet', {})
                subnet_id = subnet.get('subnetId')
                if subnet_id:
                    resource_ids.add(subnet_id)
                    
            elif resource_type == 'route':
                route_table = response_elements.get('routeTable', {})
                route_table_id = route_table.get('routeTableId')
                if route_table_id:
                    resource_ids.add(route_table_id)
                    
            elif resource_type == 'ec2':
                # RunInstances는 instancesSet에 여러 인스턴스가 있을 수 있음
                instances_set = response_elements.get('instancesSet', {})
                items = instances_set.get('items', [])
                for item in items:
                    instance_id = item.get('instanceId')
                    if instance_id:
                        resource_ids.add(instance_id)
            
            elif resource_type == 'elb':
                # CreateLoadBalancer 응답에서 LoadBalancer ARN 추출
                load_balancers = response_elements.get('loadBalancers', [])
                for lb in load_balancers:
                    lb_arn = lb.get('loadBalancerArn')
                    if lb_arn:
                        resource_ids.add(lb_arn)
            
            # Resources 필드에서도 추출 시도 (백업)
            for resource in event.get('Resources', []):
                resource_name = resource.get('ResourceName', '')
                resource_type_name = resource.get('ResourceType', '')
                
                # 리소스 타입에 맞는 ID 패턴 확인
                if resource_type == 'vpc' and resource_name.startswith('vpc-'):
                    resource_ids.add(resource_name)
                elif resource_type == 'subnet' and resource_name.startswith('subnet-'):
                    resource_ids.add(resource_name)
                elif resource_type == 'route' and resource_name.startswith('rtb-'):
                    resource_ids.add(resource_name)
                elif resource_type == 'ec2' and resource_name.startswith('i-'):
                    resource_ids.add(resource_name)
                elif resource_type == 'elb' and 'loadbalancer/' in resource_name.lower():
                    # ELB ARN 패턴: arn:aws:elasticloadbalancing:region:account:loadbalancer/...
                    resource_ids.add(resource_name)
                    
        except Exception as e:
            logger.warning(f"Error parsing CloudTrail event: {str(e)}")
        
        return resource_ids
    
    def is_resource_created_after(self, resource_type: str, resource_id: str) -> bool:
        """
        리소스가 since_datetime 이후에 생성되었는지 확인합니다.
        
        Args:
            resource_type: 리소스 타입
            resource_id: 리소스 ID
        
        Returns:
            since_datetime 이후 생성되었으면 True
        """
        created_ids = self.get_created_resource_ids(resource_type)
        return resource_id in created_ids
