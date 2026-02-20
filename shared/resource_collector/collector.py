"""
리소스 수집기

ThreadPoolExecutor를 사용하여 리전별, 리소스별 병렬 수집을 수행합니다.
"""

import os
import json
import logging
from pathlib import Path
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Optional, Set
from dataclasses import dataclass, field
import boto3

from .vpc_collector import VPCCollector, SubnetCollector, RouteTableCollector
from .ec2_collector import EC2Collector, EC2SecurityGroupCollector
from .elb_collector import ELBCollector, ELBTargetGroupCollector, ELBSecurityGroupCollector
from .cloudtrail_filter import CloudTrailFilter

logger = logging.getLogger(__name__)


# 수집 가능한 리전 목록 (필요시 조정)
DEFAULT_REGIONS = [
    'us-east-1',
    'us-east-2',
    'us-west-1',
    'us-west-2',
    'ap-northeast-1',
    'ap-northeast-2',
    'ap-northeast-3',
    'ap-southeast-1',
    'ap-southeast-2',
    'ap-south-1',
    'eu-west-1',
    'eu-west-2',
    'eu-west-3',
    'eu-central-1',
    'eu-north-1',
    'sa-east-1',
    'ca-central-1'
]


@dataclass
class CollectionResult:
    """수집 결과"""
    region: str
    resource_type: str
    data: list[dict[str, Any]] = field(default_factory=list)
    error: str = ""
    
    @property
    def success(self) -> bool:
        return not self.error


@dataclass
class RegionCollectionResult:
    """리전별 수집 결과"""
    region: str
    results: dict[str, CollectionResult] = field(default_factory=dict)
    collected_sg_ids: set = field(default_factory=set)


@dataclass
class ResourceFilter:
    """리전별 리소스 필터 (CloudTrail 기반)"""
    vpc_ids: Optional[Set[str]] = None
    subnet_ids: Optional[Set[str]] = None
    route_table_ids: Optional[Set[str]] = None
    ec2_ids: Optional[Set[str]] = None
    elb_arns: Optional[Set[str]] = None


class ResourceCollector:
    """
    리소스 수집기
    
    ThreadPoolExecutor를 사용하여 병렬로 AWS 리소스를 수집합니다.
    - 리전별로 먼저 쓰레드를 생성
    - 각 리전 쓰레드 안에서 리소스 항목별로 쓰레드를 생성
    """
    
    # 리소스 타입별 서비스 매핑
    RESOURCE_SERVICES = {
        'vpc': 'vpc',
        'subnet': 'vpc',
        'route': 'vpc',
        'ec2': 'ec2',
        'ec2-sg': 'ec2',
        'elb': 'elb',
        'elb-tg': 'elb',
        'elb-sg': 'elb',
        'rds-sg': 'rds'  # 추후 RDS 추가 시 사용
    }
    
    # 수집 순서 (의존성 고려)
    VPC_RESOURCES = ['vpc', 'subnet', 'route']
    EC2_RESOURCES = ['ec2', 'ec2-sg']
    ELB_RESOURCES = ['elb', 'elb-tg', 'elb-sg']
    # RDS_RESOURCES = ['rds', 'rds-sg']  # 추후 RDS 추가 시 사용
    
    def __init__(
        self,
        session: boto3.Session,
        account_id: str,
        account_name: str = "",
        regions: list[str] = None,
        max_region_workers: int = 5,
        max_resource_workers: int = 3,
        since_datetime: Optional[datetime] = None
    ):
        """
        ResourceCollector 초기화
        
        Args:
            session: boto3 세션 (대상 계정에 Assume Role된 세션)
            account_id: AWS 계정 ID
            account_name: AWS 계정 이름
            regions: 수집할 리전 목록 (None이면 기본 리전)
            max_region_workers: 리전별 병렬 워커 수
            max_resource_workers: 리소스별 병렬 워커 수
            since_datetime: 이 날짜 이후 생성된 리소스만 수집 (None이면 전체)
        """
        self.session = session
        self.account_id = account_id
        self.account_name = account_name or account_id
        self.regions = regions or DEFAULT_REGIONS
        self.max_region_workers = max_region_workers
        self.max_resource_workers = max_resource_workers
        self.since_datetime = since_datetime
        
        # 수집 결과 저장
        self.results: dict[str, dict[str, list]] = {}
        
        # 출력 디렉토리 설정
        self.output_dir = self._get_output_dir()
    
    def _get_output_dir(self) -> Path:
        """출력 디렉토리를 결정합니다."""
        # Lambda 환경인지 확인
        if os.environ.get('AWS_LAMBDA_FUNCTION_NAME'):
            # Lambda 환경: /tmp/output
            output_dir = Path('/tmp/output')
        else:
            # 로컬 환경: ./output
            output_dir = Path('./output')
        
        # 디렉토리 생성
        output_dir.mkdir(parents=True, exist_ok=True)
        logger.info(f"Output directory: {output_dir.absolute()}")
        
        return output_dir
    
    def collect_all(self) -> dict[str, list[dict[str, Any]]]:
        """
        모든 리전의 모든 리소스를 수집합니다.
        
        Returns:
            서비스별 수집 결과 딕셔너리
        """
        logger.info(f"Starting resource collection for account {self.account_id}")
        logger.info(f"Regions: {len(self.regions)}, Region workers: {self.max_region_workers}, Resource workers: {self.max_resource_workers}")
        
        if self.since_datetime:
            logger.info(f"Filtering resources created since: {self.since_datetime}")
        
        # 결과 초기화
        all_results = {
            'vpc': [],
            'subnet': [],
            'route': [],
            'ec2': [],
            'ec2-sg': [],
            'elb': [],
            'elb-tg': [],
            'elb-sg': [],
            # 'rds': [],      # 추후 RDS 추가 시 사용
            # 'rds-sg': [],   # 추후 RDS 추가 시 사용
        }
        
        # 리전별 병렬 수집
        with ThreadPoolExecutor(max_workers=self.max_region_workers) as executor:
            futures = {
                executor.submit(self._collect_region, region): region
                for region in self.regions
            }
            
            for future in as_completed(futures):
                region = futures[future]
                try:
                    region_result = future.result()
                    
                    # 결과 병합
                    for resource_type, result in region_result.results.items():
                        if result.success:
                            all_results[resource_type].extend(result.data)
                        else:
                            logger.warning(f"Failed to collect {resource_type} in {region}: {result.error}")
                    
                except Exception as e:
                    logger.error(f"Error collecting region {region}: {str(e)}")
        
        # 결과 저장
        self.results = all_results
        self._save_results()
        
        logger.info(f"Collection completed. Results: {', '.join(f'{k}={len(v)}' for k, v in all_results.items())}")
        
        return all_results
    
    def _collect_region(self, region: str) -> RegionCollectionResult:
        """
        단일 리전의 리소스를 수집합니다.
        리소스 항목별로 병렬 수집합니다.
        
        Args:
            region: AWS 리전
        
        Returns:
            리전별 수집 결과
        """
        logger.info(f"Collecting resources in region: {region}")
        
        region_result = RegionCollectionResult(region=region)
        
        # 공유할 매핑 정보
        vpc_map: dict[str, str] = {}
        subnet_map: dict[str, str] = {}
        collected_sg_ids: set = set()
        
        # CloudTrail 기반 필터 생성 (since_datetime이 있는 경우)
        resource_filter = self._get_resource_filter(region)
        
        try:
            # 1단계: VPC 관련 리소스 수집 (병렬)
            vpc_results = self._collect_vpc_resources(region, vpc_map, subnet_map, resource_filter)
            region_result.results.update(vpc_results)
            
            # VPC 맵 업데이트
            for vpc_data in vpc_results.get('vpc', CollectionResult(region, 'vpc')).data:
                vpc_map[vpc_data['id']] = vpc_data['name']
            
            # Subnet 맵 업데이트
            for subnet_data in vpc_results.get('subnet', CollectionResult(region, 'subnet')).data:
                subnet_id = subnet_data['id']
                subnet_name = subnet_data['name']
                subnet_map[subnet_id] = subnet_name
            
            # 2단계: EC2 관련 리소스 수집 (병렬)
            ec2_results = self._collect_ec2_resources(region, vpc_map, subnet_map, collected_sg_ids, resource_filter)
            region_result.results.update(ec2_results)
            region_result.collected_sg_ids = collected_sg_ids
            
            # 3단계: ELB 관련 리소스 수집
            elb_results = self._collect_elb_resources(region, vpc_map, subnet_map, resource_filter)
            region_result.results.update(elb_results)
            
        except Exception as e:
            logger.error(f"Error in region {region}: {str(e)}")
        
        return region_result
    
    def _get_resource_filter(self, region: str) -> Optional[ResourceFilter]:
        """
        CloudTrail을 사용하여 리소스 필터를 생성합니다.
        
        Args:
            region: AWS 리전
        
        Returns:
            리소스 필터 (since_datetime이 없으면 None)
        """
        if not self.since_datetime:
            return None
        
        logger.info(f"Getting CloudTrail filter for region {region} since {self.since_datetime}")
        
        try:
            cloudtrail_filter = CloudTrailFilter(
                session=self.session,
                region=region,
                since_datetime=self.since_datetime
            )
            
            # 각 리소스 타입에 대해 생성된 리소스 ID 조회
            resource_filter = ResourceFilter(
                vpc_ids=cloudtrail_filter.get_created_resource_ids('vpc'),
                subnet_ids=cloudtrail_filter.get_created_resource_ids('subnet'),
                route_table_ids=cloudtrail_filter.get_created_resource_ids('route'),
                ec2_ids=cloudtrail_filter.get_created_resource_ids('ec2'),
                elb_arns=cloudtrail_filter.get_created_resource_ids('elb')
            )
            
            logger.info(f"CloudTrail filter for {region}: "
                       f"VPCs={len(resource_filter.vpc_ids or set())}, "
                       f"Subnets={len(resource_filter.subnet_ids or set())}, "
                       f"Routes={len(resource_filter.route_table_ids or set())}, "
                       f"EC2s={len(resource_filter.ec2_ids or set())}, "
                       f"ELBs={len(resource_filter.elb_arns or set())}")
            
            return resource_filter
            
        except Exception as e:
            logger.error(f"Error getting CloudTrail filter for {region}: {str(e)}")
            # 필터 생성 실패 시 전체 수집
            return None
    
    def _collect_vpc_resources(
        self,
        region: str,
        vpc_map: dict[str, str],
        subnet_map: dict[str, str],
        resource_filter: Optional[ResourceFilter] = None
    ) -> dict[str, CollectionResult]:
        """VPC 관련 리소스를 병렬로 수집합니다."""
        results = {}
        
        # 필터에서 리소스 ID 추출
        vpc_filter_ids = resource_filter.vpc_ids if resource_filter else None
        subnet_filter_ids = resource_filter.subnet_ids if resource_filter else None
        route_filter_ids = resource_filter.route_table_ids if resource_filter else None
        
        # 필터가 있고 해당 리소스가 없으면 빈 결과 반환
        if resource_filter:
            if vpc_filter_ids is not None and len(vpc_filter_ids) == 0:
                results['vpc'] = CollectionResult(region, 'vpc', [])
            if subnet_filter_ids is not None and len(subnet_filter_ids) == 0:
                results['subnet'] = CollectionResult(region, 'subnet', [])
            if route_filter_ids is not None and len(route_filter_ids) == 0:
                results['route'] = CollectionResult(region, 'route', [])
        
        # VPC 수집 (필터에 ID가 있거나 필터가 없는 경우)
        if 'vpc' not in results:
            vpc_collector = VPCCollector(self.session, region, vpc_filter_ids)
            try:
                vpc_data = vpc_collector.collect()
                results['vpc'] = CollectionResult(region, 'vpc', vpc_data)
                
                # VPC 맵 업데이트
                for vpc in vpc_data:
                    vpc_map[vpc['id']] = vpc['name']
            except Exception as e:
                results['vpc'] = CollectionResult(region, 'vpc', error=str(e))
        
        # Subnet과 Route Table 병렬 수집
        with ThreadPoolExecutor(max_workers=self.max_resource_workers) as executor:
            futures = {}
            
            # Subnet (필터에 ID가 있거나 필터가 없는 경우)
            if 'subnet' not in results:
                subnet_collector = SubnetCollector(self.session, region, vpc_map, subnet_filter_ids)
                futures[executor.submit(subnet_collector.collect)] = 'subnet'
            
            # Route Table (필터에 ID가 있거나 필터가 없는 경우)
            if 'route' not in results:
                route_collector = RouteTableCollector(self.session, region, vpc_map, route_filter_ids)
                futures[executor.submit(route_collector.collect)] = 'route'
            
            for future in as_completed(futures):
                resource_type = futures[future]
                try:
                    data = future.result()
                    results[resource_type] = CollectionResult(region, resource_type, data)
                    
                    # Subnet 맵 업데이트
                    if resource_type == 'subnet':
                        for subnet in data:
                            subnet_map[subnet['id']] = subnet['name']
                            
                except Exception as e:
                    results[resource_type] = CollectionResult(region, resource_type, error=str(e))
        
        return results
    
    def _collect_ec2_resources(
        self,
        region: str,
        vpc_map: dict[str, str],
        subnet_map: dict[str, str],
        collected_sg_ids: set,
        resource_filter: Optional[ResourceFilter] = None
    ) -> dict[str, CollectionResult]:
        """EC2 관련 리소스를 병렬로 수집합니다."""
        results = {}
        
        # 필터에서 EC2 ID 추출
        ec2_filter_ids = resource_filter.ec2_ids if resource_filter else None
        
        # 필터가 있고 EC2 ID가 없으면 빈 결과 반환
        if resource_filter and ec2_filter_ids is not None and len(ec2_filter_ids) == 0:
            results['ec2'] = CollectionResult(region, 'ec2', [])
            results['ec2-sg'] = CollectionResult(region, 'ec2-sg', [])
            return results
        
        # EC2를 먼저 수집 (Security Group ID 수집)
        ec2_collector = EC2Collector(self.session, region, vpc_map, subnet_map, ec2_filter_ids)
        try:
            ec2_data = ec2_collector.collect()
            results['ec2'] = CollectionResult(region, 'ec2', ec2_data)
            
            # 수집된 Security Group ID 업데이트
            collected_sg_ids.update(ec2_collector.collected_security_group_ids)
        except Exception as e:
            results['ec2'] = CollectionResult(region, 'ec2', error=str(e))
        
        # EC2 Security Group 수집 (EC2에 연결된 것만 - 필터와 무관하게 EC2 기준으로)
        if collected_sg_ids:
            sg_collector = EC2SecurityGroupCollector(self.session, region, vpc_map, collected_sg_ids)
            try:
                sg_data = sg_collector.collect()
                results['ec2-sg'] = CollectionResult(region, 'ec2-sg', sg_data)
            except Exception as e:
                results['ec2-sg'] = CollectionResult(region, 'ec2-sg', error=str(e))
        else:
            results['ec2-sg'] = CollectionResult(region, 'ec2-sg', [])
        
        return results
    
    def _collect_elb_resources(
        self,
        region: str,
        vpc_map: dict[str, str],
        subnet_map: dict[str, str],
        resource_filter: Optional[ResourceFilter] = None
    ) -> dict[str, CollectionResult]:
        """ELB 관련 리소스를 수집합니다."""
        results = {}
        
        # 필터에서 ELB ARN 추출
        elb_filter_arns = resource_filter.elb_arns if resource_filter else None
        
        # 필터가 있고 ELB ARN이 없으면 빈 결과 반환
        if resource_filter and elb_filter_arns is not None and len(elb_filter_arns) == 0:
            results['elb'] = CollectionResult(region, 'elb', [])
            results['elb-tg'] = CollectionResult(region, 'elb-tg', [])
            results['elb-sg'] = CollectionResult(region, 'elb-sg', [])
            return results
        
        # ELB 수집 (ALB/NLB만)
        elb_collector = ELBCollector(self.session, region, vpc_map, subnet_map, elb_filter_arns)
        try:
            elb_data = elb_collector.collect()
            results['elb'] = CollectionResult(region, 'elb', elb_data)
            
            # 연결된 Target Group과 Security Group 수집
            collected_tg_arns = elb_collector.collected_target_group_arns
            collected_sg_ids = elb_collector.collected_security_group_ids
            
            # Target Group 수집 (ELB에 연결된 것만, 중복 없음)
            if collected_tg_arns:
                tg_collector = ELBTargetGroupCollector(self.session, region, collected_tg_arns)
                try:
                    tg_data = tg_collector.collect()
                    results['elb-tg'] = CollectionResult(region, 'elb-tg', tg_data)
                except Exception as e:
                    results['elb-tg'] = CollectionResult(region, 'elb-tg', error=str(e))
            else:
                results['elb-tg'] = CollectionResult(region, 'elb-tg', [])
            
            # ELB Security Group 수집 (ELB에 연결된 것만)
            if collected_sg_ids:
                sg_collector = ELBSecurityGroupCollector(self.session, region, vpc_map, collected_sg_ids)
                try:
                    sg_data = sg_collector.collect()
                    results['elb-sg'] = CollectionResult(region, 'elb-sg', sg_data)
                except Exception as e:
                    results['elb-sg'] = CollectionResult(region, 'elb-sg', error=str(e))
            else:
                results['elb-sg'] = CollectionResult(region, 'elb-sg', [])
                
        except Exception as e:
            results['elb'] = CollectionResult(region, 'elb', error=str(e))
            results['elb-tg'] = CollectionResult(region, 'elb-tg', [])
            results['elb-sg'] = CollectionResult(region, 'elb-sg', [])
        
        return results
    
    def _save_results(self):
        """수집 결과를 JSON 파일로 저장합니다."""
        logger.info(f"Saving results to {self.output_dir}")
        
        for resource_type, data in self.results.items():
            if not data:
                continue
            
            # 파일명: {계정ID}-{서비스}.json
            filename = f"{self.account_id}-{resource_type}.json"
            filepath = self.output_dir / filename
            
            try:
                with open(filepath, 'w', encoding='utf-8') as f:
                    json.dump(data, f, ensure_ascii=False, indent=2, default=str)
                
                logger.info(f"Saved {len(data)} {resource_type} records to {filepath}")
            except Exception as e:
                logger.error(f"Error saving {resource_type} to {filepath}: {str(e)}")
    
    def get_output_files(self) -> list[Path]:
        """생성된 출력 파일 목록을 반환합니다."""
        files = []
        for resource_type in self.results.keys():
            filename = f"{self.account_id}-{resource_type}.json"
            filepath = self.output_dir / filename
            if filepath.exists():
                files.append(filepath)
        return files
