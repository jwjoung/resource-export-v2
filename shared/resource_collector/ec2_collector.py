"""
EC2 관련 리소스 수집기

EC2, Security Group 리소스를 수집합니다.
"""

import logging
from typing import Any, Optional, Set
from .base import BaseResourceCollector

logger = logging.getLogger(__name__)


class EC2Collector(BaseResourceCollector):
    """EC2 인스턴스 리소스 수집기"""
    
    SERVICE_NAME = "ec2"
    RESOURCE_TYPE = "ec2"
    
    def __init__(
        self,
        session,
        region,
        vpc_map: dict[str, str] = None,
        subnet_map: dict[str, str] = None,
        filter_resource_ids: Optional[Set[str]] = None
    ):
        """
        EC2Collector 초기화
        
        Args:
            session: boto3 세션
            region: AWS 리전
            vpc_map: VPC ID -> VPC Name 매핑
            subnet_map: Subnet ID -> Subnet Name 매핑
            filter_resource_ids: 수집할 인스턴스 ID 집합
        """
        super().__init__(session, region, filter_resource_ids)
        self.vpc_map = vpc_map or {}
        self.subnet_map = subnet_map or {}
        self._collected_sg_ids = set()  # 수집된 Security Group ID
    
    @property
    def collected_security_group_ids(self) -> set:
        """수집된 EC2에 연결된 Security Group ID 목록을 반환합니다."""
        return self._collected_sg_ids
    
    def collect(self) -> list[dict[str, Any]]:
        """EC2 인스턴스를 수집합니다."""
        logger.info(f"Collecting EC2 instances in {self.region}" +
                   (f" (filtered: {len(self.filter_resource_ids)} IDs)" if self.filter_resource_ids else ""))
        
        try:
            # VPC/Subnet 맵이 없으면 먼저 조회
            if not self.vpc_map or not self.subnet_map:
                self._build_resource_maps()
            
            # 필터가 있으면 해당 인스턴스만 조회 (개별 조회로 NotFound 처리)
            if self.filter_resource_ids:
                reservations = []
                for instance_id in self.filter_resource_ids:
                    try:
                        resp = self.client.describe_instances(InstanceIds=[instance_id])
                        reservations.extend(resp.get('Reservations', []))
                    except self.client.exceptions.ClientError as e:
                        if 'InvalidInstanceID.NotFound' in str(e):
                            logger.debug(f"EC2 instance not found: {instance_id}")
                            continue
                        raise
                response = {'Reservations': reservations}
            else:
                response = self.client.describe_instances()
            
            instances = []
            
            for reservation in response.get('Reservations', []):
                for instance in reservation.get('Instances', []):
                    instance_id = instance.get('InstanceId', '')
                    
                    # 필터 확인
                    if not self.should_include_resource(instance_id):
                        continue
                    
                    instance_data = self._parse_instance(instance)
                    instances.append(instance_data)
            
            if self.filter_resource_ids:
                logger.info(f"Collected {len(instances)} EC2 instances in {self.region} (requested: {len(self.filter_resource_ids)})")
            else:
                logger.info(f"Collected {len(instances)} EC2 instances in {self.region}")
            return instances
        
        except Exception as e:
            logger.error(f"Error collecting EC2 instances in {self.region}: {str(e)}")
            return []
    
    def _parse_instance(self, instance: dict) -> dict[str, Any]:
        """EC2 인스턴스 정보를 파싱합니다."""
        vpc_id = instance.get('VpcId', '')
        vpc_name = self.vpc_map.get(vpc_id, '-')
        
        subnet_id = instance.get('SubnetId', '')
        subnet_name = self.subnet_map.get(subnet_id, '-')
        
        # Security Groups
        security_groups = []
        for sg in instance.get('SecurityGroups', []):
            sg_id = sg.get('GroupId', '')
            sg_name = sg.get('GroupName', '')
            security_groups.append(f"{sg_name} / {sg_id}")
            self._collected_sg_ids.add(sg_id)
        
        # Volumes
        volumes = []
        for block_device in instance.get('BlockDeviceMappings', []):
            ebs = block_device.get('Ebs', {})
            if ebs:
                volumes.append({
                    'volume_id': ebs.get('VolumeId', ''),
                    'volume_type': '',  # describe_volumes 필요
                    'volume_size': 0    # describe_volumes 필요
                })
        
        # 볼륨 상세 정보 조회
        if volumes:
            volumes = self._get_volume_details([v['volume_id'] for v in volumes])
        
        # IAM Role
        iam_role = '-'
        if instance.get('IamInstanceProfile'):
            arn = instance['IamInstanceProfile'].get('Arn', '')
            # arn:aws:iam::123456789012:instance-profile/MyRole
            if '/' in arn:
                iam_role = arn.split('/')[-1]
        
        # Platform
        platform = instance.get('PlatformDetails', 'Linux/UNIX')
        if not platform:
            platform = 'Windows' if instance.get('Platform') == 'windows' else 'Linux/UNIX'
        
        return {
            'name': self.get_name_tag(instance.get('Tags')),
            'id': instance.get('InstanceId', ''),
            'state': instance.get('State', {}).get('Name', ''),
            'instance_type': instance.get('InstanceType', ''),
            'region': self.region,
            'availability_zone': instance.get('Placement', {}).get('AvailabilityZone', ''),
            'vpc_info': self.format_name_id(vpc_name, vpc_id) if vpc_id else '-',
            'subnet_info': self.format_name_id(subnet_name, subnet_id) if subnet_id else '-',
            'public_ip': instance.get('PublicIpAddress', '-') or '-',
            'private_ip': instance.get('PrivateIpAddress', '-') or '-',
            'security_group': ', '.join(security_groups) if security_groups else '-',
            'iam_role': iam_role,
            'key_pair': instance.get('KeyName', '-') or '-',
            'ami_id': instance.get('ImageId', ''),
            'platform': platform,
            'volumes': volumes,
            'launch_time': instance.get('LaunchTime', '').isoformat() if instance.get('LaunchTime') else '',
            'detailed_monitoring': instance.get('Monitoring', {}).get('State', 'disabled').capitalize()
        }
    
    def _build_resource_maps(self):
        """VPC, Subnet ID -> Name 매핑을 구축합니다."""
        try:
            # VPC
            vpc_response = self.client.describe_vpcs()
            for vpc in vpc_response.get('Vpcs', []):
                vpc_id = vpc.get('VpcId', '')
                vpc_name = self.get_name_tag(vpc.get('Tags'))
                self.vpc_map[vpc_id] = vpc_name
            
            # Subnet
            subnet_response = self.client.describe_subnets()
            for subnet in subnet_response.get('Subnets', []):
                subnet_id = subnet.get('SubnetId', '')
                subnet_name = self.get_name_tag(subnet.get('Tags'))
                self.subnet_map[subnet_id] = subnet_name
                
        except Exception as e:
            logger.error(f"Error building resource maps: {str(e)}")
    
    def _get_volume_details(self, volume_ids: list[str]) -> list[dict]:
        """볼륨 상세 정보를 조회합니다."""
        if not volume_ids:
            return []
        
        try:
            response = self.client.describe_volumes(VolumeIds=volume_ids)
            volumes = []
            
            for vol in response.get('Volumes', []):
                volumes.append({
                    'volume_id': vol.get('VolumeId', ''),
                    'volume_type': vol.get('VolumeType', ''),
                    'volume_size': vol.get('Size', 0)
                })
            
            return volumes
        except Exception as e:
            logger.error(f"Error getting volume details: {str(e)}")
            return [{'volume_id': vid, 'volume_type': '-', 'volume_size': 0} for vid in volume_ids]


class EC2SecurityGroupCollector(BaseResourceCollector):
    """EC2용 Security Group 리소스 수집기"""
    
    SERVICE_NAME = "ec2"
    RESOURCE_TYPE = "ec2-sg"
    
    def __init__(self, session, region, vpc_map: dict[str, str] = None, target_sg_ids: set = None):
        """
        EC2SecurityGroupCollector 초기화
        
        Args:
            session: boto3 세션
            region: AWS 리전
            vpc_map: VPC ID -> VPC Name 매핑
            target_sg_ids: 수집할 Security Group ID 집합 (EC2에 연결된 SG만)
        """
        super().__init__(session, region)
        self.vpc_map = vpc_map or {}
        self.target_sg_ids = target_sg_ids
    
    def collect(self) -> list[dict[str, Any]]:
        """EC2에 연결된 Security Group을 수집합니다."""
        logger.info(f"Collecting EC2 Security Groups in {self.region}")
        
        try:
            # VPC 맵이 없으면 먼저 조회
            if not self.vpc_map:
                self._build_vpc_map()
            
            # 대상 SG가 지정되어 있으면 해당 SG만 조회
            if self.target_sg_ids:
                response = self.client.describe_security_groups(
                    GroupIds=list(self.target_sg_ids)
                )
            else:
                response = self.client.describe_security_groups()
            
            security_groups = []
            
            for sg in response.get('SecurityGroups', []):
                sg_data = self._parse_security_group(sg)
                security_groups.append(sg_data)
            
            logger.info(f"Collected {len(security_groups)} EC2 Security Groups in {self.region}")
            return security_groups
            
        except Exception as e:
            logger.error(f"Error collecting EC2 Security Groups in {self.region}: {str(e)}")
            return []
    
    def _parse_security_group(self, sg: dict) -> dict[str, Any]:
        """Security Group 정보를 파싱합니다."""
        vpc_id = sg.get('VpcId', '')
        vpc_name = self.vpc_map.get(vpc_id, '-')
        
        # Inbound Rules
        inbound_rules = []
        for rule in sg.get('IpPermissions', []):
            protocol = rule.get('IpProtocol', '')
            
            # 포트 범위
            from_port = rule.get('FromPort')
            to_port = rule.get('ToPort')
            
            if protocol == '-1':
                port_range = 'ALL'
            elif from_port == to_port:
                port_range = str(from_port) if from_port is not None else 'ALL'
            else:
                port_range = f"{from_port} - {to_port}" if from_port is not None else 'ALL'
            
            # Sources
            sources = []
            
            # IP ranges
            for ip_range in rule.get('IpRanges', []):
                sources.append({
                    'source': ip_range.get('CidrIp', ''),
                    'description': ip_range.get('Description', '-') or '-'
                })
            
            # IPv6 ranges
            for ip_range in rule.get('Ipv6Ranges', []):
                sources.append({
                    'source': ip_range.get('CidrIpv6', ''),
                    'description': ip_range.get('Description', '-') or '-'
                })
            
            # Security Group references
            for sg_ref in rule.get('UserIdGroupPairs', []):
                sources.append({
                    'source': sg_ref.get('GroupId', ''),
                    'description': sg_ref.get('Description', '-') or '-'
                })
            
            # Prefix lists
            for prefix in rule.get('PrefixListIds', []):
                sources.append({
                    'source': prefix.get('PrefixListId', ''),
                    'description': prefix.get('Description', '-') or '-'
                })
            
            if sources:
                inbound_rules.append({
                    'protocol': protocol if protocol != '-1' else 'ALL',
                    'port_range': port_range,
                    'sources': sources
                })
        
        return {
            'name': sg.get('GroupName', ''),
            'id': sg.get('GroupId', ''),
            'vpc_info': self.format_name_id(vpc_name, vpc_id) if vpc_id else '-',
            'inbound_rules': inbound_rules,
            'region': self.region
        }
    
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
