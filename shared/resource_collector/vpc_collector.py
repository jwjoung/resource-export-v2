"""
VPC 관련 리소스 수집기

VPC, Subnet, Route Table 리소스를 수집합니다.
"""

import logging
from typing import Any, Optional, Set
from .base import BaseResourceCollector

logger = logging.getLogger(__name__)


class VPCCollector(BaseResourceCollector):
    """VPC 리소스 수집기"""
    
    SERVICE_NAME = "ec2"
    RESOURCE_TYPE = "vpc"
    
    def collect(self) -> list[dict[str, Any]]:
        """VPC 리소스를 수집합니다."""
        logger.info(f"Collecting VPCs in {self.region}" + 
                   (f" (filtered: {len(self.filter_resource_ids)} IDs)" if self.filter_resource_ids else ""))
        
        if self.filter_resource_ids:
            logger.debug(f"Filter VPC IDs: {self.filter_resource_ids}")
        
        try:
            # 필터가 있으면 해당 VPC만 조회
            if self.filter_resource_ids:
                # 한 번에 조회하면 하나라도 없으면 에러나므로, 하나씩 조회
                vpcs = []
                for vpc_id in self.filter_resource_ids:
                    try:
                        resp = self.client.describe_vpcs(VpcIds=[vpc_id])
                        vpcs.extend(resp.get('Vpcs', []))
                    except self.client.exceptions.ClientError as e:
                        if 'InvalidVpcID.NotFound' in str(e):
                            logger.debug(f"VPC not found: {vpc_id}")
                            continue
                        raise
                response = {'Vpcs': vpcs}
            else:
                response = self.client.describe_vpcs()
            
            vpcs = []
            
            for vpc in response.get('Vpcs', []):
                vpc_id = vpc.get('VpcId', '')
                
                # 필터 확인 (describe_vpcs에서 이미 필터링되지만 안전하게)
                if not self.should_include_resource(vpc_id):
                    continue
                
                vpc_data = {
                    'name': self.get_name_tag(vpc.get('Tags')),
                    'id': vpc_id,
                    'cidr': vpc.get('CidrBlock', ''),
                    'region': self.region
                }
                vpcs.append(vpc_data)
            
            if self.filter_resource_ids:
                logger.info(f"Collected {len(vpcs)} VPCs in {self.region} (requested: {len(self.filter_resource_ids)})")
            else:
                logger.info(f"Collected {len(vpcs)} VPCs in {self.region}")
            return vpcs
            
        except Exception as e:
            logger.error(f"Error collecting VPCs in {self.region}: {str(e)}")
            return []


class SubnetCollector(BaseResourceCollector):
    """Subnet 리소스 수집기"""
    
    SERVICE_NAME = "ec2"
    RESOURCE_TYPE = "subnet"
    
    def __init__(
        self,
        session,
        region,
        vpc_map: dict[str, str] = None,
        filter_resource_ids: Optional[Set[str]] = None
    ):
        """
        SubnetCollector 초기화
        
        Args:
            session: boto3 세션
            region: AWS 리전
            vpc_map: VPC ID -> VPC Name 매핑
            filter_resource_ids: 수집할 서브넷 ID 집합
        """
        super().__init__(session, region, filter_resource_ids)
        self.vpc_map = vpc_map or {}
    
    def collect(self) -> list[dict[str, Any]]:
        """Subnet 리소스를 수집합니다."""
        logger.info(f"Collecting Subnets in {self.region}" +
                   (f" (filtered: {len(self.filter_resource_ids)} IDs)" if self.filter_resource_ids else ""))
        
        try:
            # VPC 맵이 없으면 먼저 VPC 정보 조회
            if not self.vpc_map:
                self._build_vpc_map()
            
            # Route Table 정보 조회 (서브넷 타입 판단용)
            route_tables = self._get_route_tables()
            
            # 필터가 있으면 해당 서브넷만 조회 (개별 조회로 NotFound 처리)
            if self.filter_resource_ids:
                subnet_list = []
                for subnet_id in self.filter_resource_ids:
                    try:
                        resp = self.client.describe_subnets(SubnetIds=[subnet_id])
                        subnet_list.extend(resp.get('Subnets', []))
                    except self.client.exceptions.ClientError as e:
                        if 'InvalidSubnetID.NotFound' in str(e):
                            logger.debug(f"Subnet not found: {subnet_id}")
                            continue
                        raise
                response = {'Subnets': subnet_list}
            else:
                response = self.client.describe_subnets()
            
            subnets = []
            
            for subnet in response.get('Subnets', []):
                vpc_id = subnet.get('VpcId', '')
                vpc_name = self.vpc_map.get(vpc_id, '-')
                subnet_id = subnet.get('SubnetId', '')
                
                # 필터 확인
                if not self.should_include_resource(subnet_id):
                    continue
                
                # 서브넷 타입 판단 (IGW 연결 여부)
                subnet_type = self._determine_subnet_type(subnet_id, route_tables)
                
                subnet_data = {
                    'name': self.get_name_tag(subnet.get('Tags')),
                    'vpc_info': self.format_name_id(vpc_name, vpc_id),
                    'id': subnet_id,
                    'cidr': subnet.get('CidrBlock', ''),
                    'subnet_type': subnet_type,
                    'region': self.region,
                    'availability_zone': subnet.get('AvailabilityZone', '')
                }
                subnets.append(subnet_data)
            
            if self.filter_resource_ids:
                logger.info(f"Collected {len(subnets)} Subnets in {self.region} (requested: {len(self.filter_resource_ids)})")
            else:
                logger.info(f"Collected {len(subnets)} Subnets in {self.region}")
            return subnets
            
        except Exception as e:
            logger.error(f"Error collecting Subnets in {self.region}: {str(e)}")
            return []
    
    def _build_vpc_map(self):
        """VPC ID -> Name 매핑을 구축합니다."""
        try:
            response = self.client.describe_vpcs()
            for vpc in response.get('Vpcs', []):
                vpc_id = vpc.get('VpcId', '')
                vpc_name = self.get_name_tag(vpc.get('Tags'))
                self.vpc_map[vpc_id] = vpc_name
        except Exception as e:
            logger.error(f"Error building VPC map: {str(e)}")
    
    def _get_route_tables(self) -> list[dict]:
        """Route Table 목록을 조회합니다."""
        try:
            response = self.client.describe_route_tables()
            return response.get('RouteTables', [])
        except Exception as e:
            logger.error(f"Error getting route tables: {str(e)}")
            return []
    
    def _determine_subnet_type(self, subnet_id: str, route_tables: list[dict]) -> str:
        """
        서브넷 타입을 판단합니다 (Public/Private).
        IGW가 연결된 Route Table에 연결되어 있으면 Public.
        """
        for rt in route_tables:
            # 해당 서브넷이 이 Route Table에 연결되어 있는지 확인
            associated = False
            for assoc in rt.get('Associations', []):
                if assoc.get('SubnetId') == subnet_id:
                    associated = True
                    break
            
            if associated:
                # IGW 경로가 있는지 확인
                for route in rt.get('Routes', []):
                    gateway_id = route.get('GatewayId', '')
                    if gateway_id.startswith('igw-'):
                        return 'public'
        
        return 'private'


class RouteTableCollector(BaseResourceCollector):
    """Route Table 리소스 수집기"""
    
    SERVICE_NAME = "ec2"
    RESOURCE_TYPE = "route"
    
    def __init__(
        self,
        session,
        region,
        vpc_map: dict[str, str] = None,
        filter_resource_ids: Optional[Set[str]] = None
    ):
        """
        RouteTableCollector 초기화
        
        Args:
            session: boto3 세션
            region: AWS 리전
            vpc_map: VPC ID -> VPC Name 매핑
            filter_resource_ids: 수집할 라우트 테이블 ID 집합
        """
        super().__init__(session, region, filter_resource_ids)
        self.vpc_map = vpc_map or {}
    
    def collect(self) -> list[dict[str, Any]]:
        """Route Table 리소스를 수집합니다."""
        logger.info(f"Collecting Route Tables in {self.region}" +
                   (f" (filtered: {len(self.filter_resource_ids)} IDs)" if self.filter_resource_ids else ""))
        
        try:
            # VPC 맵이 없으면 먼저 VPC 정보 조회
            if not self.vpc_map:
                self._build_vpc_map()
            
            # 필터가 있으면 해당 라우트 테이블만 조회 (개별 조회로 NotFound 처리)
            if self.filter_resource_ids:
                rt_list = []
                for rt_id in self.filter_resource_ids:
                    try:
                        resp = self.client.describe_route_tables(RouteTableIds=[rt_id])
                        rt_list.extend(resp.get('RouteTables', []))
                    except self.client.exceptions.ClientError as e:
                        if 'InvalidRouteTableID.NotFound' in str(e):
                            logger.debug(f"Route Table not found: {rt_id}")
                            continue
                        raise
                response = {'RouteTables': rt_list}
            else:
                response = self.client.describe_route_tables()
            
            route_tables = []
            
            for rt in response.get('RouteTables', []):
                rt_id = rt.get('RouteTableId', '')
                
                # 필터 확인
                if not self.should_include_resource(rt_id):
                    continue
                
                vpc_id = rt.get('VpcId', '')
                vpc_name = self.vpc_map.get(vpc_id, '-')
                
                # 연결된 서브넷 목록
                associated_subnets = []
                is_main = False
                for assoc in rt.get('Associations', []):
                    if assoc.get('Main', False):
                        is_main = True
                    elif assoc.get('SubnetId'):
                        associated_subnets.append(assoc.get('SubnetId'))
                
                associate_subnet_str = ', '.join(associated_subnets) if associated_subnets else ('Main RTB' if is_main else '-')
                
                # 라우트 목록
                routes = []
                for route in rt.get('Routes', []):
                    destination = route.get('DestinationCidrBlock', route.get('DestinationIpv6CidrBlock', ''))
                    
                    # 타겟 결정
                    target = (
                        route.get('GatewayId') or
                        route.get('NatGatewayId') or
                        route.get('TransitGatewayId') or
                        route.get('VpcPeeringConnectionId') or
                        route.get('NetworkInterfaceId') or
                        route.get('InstanceId') or
                        'local'
                    )
                    
                    if destination:
                        routes.append({
                            'destination': destination,
                            'target': target
                        })
                
                rt_data = {
                    'name': self.get_name_tag(rt.get('Tags')),
                    'vpc_info': self.format_name_id(vpc_name, vpc_id),
                    'id': rt_id,
                    'associate_subnet': associate_subnet_str,
                    'route': routes,
                    'region': self.region
                }
                route_tables.append(rt_data)
            
            if self.filter_resource_ids:
                logger.info(f"Collected {len(route_tables)} Route Tables in {self.region} (requested: {len(self.filter_resource_ids)})")
            else:
                logger.info(f"Collected {len(route_tables)} Route Tables in {self.region}")
            return route_tables
            
        except Exception as e:
            logger.error(f"Error collecting Route Tables in {self.region}: {str(e)}")
            return []
    
    def _build_vpc_map(self):
        """VPC ID -> Name 매핑을 구축합니다."""
        try:
            response = self.client.describe_vpcs()
            for vpc in response.get('Vpcs', []):
                vpc_id = vpc.get('VpcId', '')
                vpc_name = self.get_name_tag(vpc.get('Tags'))
                self.vpc_map[vpc_id] = vpc_name
        except Exception as e:
            logger.error(f"Error building VPC map: {str(e)}")
