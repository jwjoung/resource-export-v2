"""
ELB 관련 리소스 수집기

ALB, NLB, 대상 그룹, 보안 그룹을 수집합니다.
"""

import logging
from typing import Any, Optional, Set
from .base import BaseResourceCollector

logger = logging.getLogger(__name__)


class ELBCollector(BaseResourceCollector):
    """ELB (ALB/NLB) 리소스 수집기"""
    
    SERVICE_NAME = "elbv2"
    RESOURCE_TYPE = "elb"
    
    def __init__(
        self,
        session,
        region,
        vpc_map: dict[str, str] = None,
        subnet_map: dict[str, str] = None,
        filter_resource_ids: Optional[Set[str]] = None
    ):
        """
        ELBCollector 초기화
        
        Args:
            session: boto3 세션
            region: AWS 리전
            vpc_map: VPC ID -> VPC Name 매핑
            subnet_map: Subnet ID -> Subnet Name 매핑
            filter_resource_ids: 수집할 로드밸런서 ARN 집합
        """
        super().__init__(session, region, filter_resource_ids)
        self.vpc_map = vpc_map or {}
        self.subnet_map = subnet_map or {}
        self._collected_sg_ids: set = set()
        self._collected_tg_arns: set = set()
        self._lb_arns: list = []
    
    @property
    def collected_security_group_ids(self) -> set:
        """수집된 ELB에 연결된 Security Group ID 목록을 반환합니다."""
        return self._collected_sg_ids
    
    @property
    def collected_target_group_arns(self) -> set:
        """수집된 ELB에 연결된 Target Group ARN 목록을 반환합니다."""
        return self._collected_tg_arns
    
    def collect(self) -> list[dict[str, Any]]:
        """ALB/NLB를 수집합니다."""
        logger.info(f"Collecting ELB (ALB/NLB) in {self.region}")
        
        try:
            # VPC/Subnet 맵이 없으면 먼저 조회
            if not self.vpc_map or not self.subnet_map:
                self._build_resource_maps()
            
            # 로드밸런서 목록 조회
            load_balancers = self._get_load_balancers()
            
            elbs = []
            
            for lb in load_balancers:
                lb_arn = lb.get('LoadBalancerArn', '')
                lb_type = lb.get('Type', '')
                
                # ALB/NLB만 수집 (CLB 제외)
                if lb_type not in ['application', 'network']:
                    logger.debug(f"Skipping non-ALB/NLB: {lb.get('LoadBalancerName')} (type: {lb_type})")
                    continue
                
                # 필터 확인
                if self.filter_resource_ids and lb_arn not in self.filter_resource_ids:
                    continue
                
                self._lb_arns.append(lb_arn)
                
                elb_data = self._parse_load_balancer(lb)
                elbs.append(elb_data)
            
            logger.info(f"Collected {len(elbs)} ELB (ALB/NLB) in {self.region}")
            return elbs
            
        except Exception as e:
            logger.error(f"Error collecting ELB in {self.region}: {str(e)}")
            return []
    
    def _get_load_balancers(self) -> list:
        """로드밸런서 목록을 조회합니다."""
        load_balancers = []
        paginator = self.client.get_paginator('describe_load_balancers')
        
        for page in paginator.paginate():
            load_balancers.extend(page.get('LoadBalancers', []))
        
        return load_balancers
    
    def _parse_load_balancer(self, lb: dict) -> dict[str, Any]:
        """로드밸런서 정보를 파싱합니다."""
        lb_arn = lb.get('LoadBalancerArn', '')
        vpc_id = lb.get('VpcId', '')
        vpc_name = self.vpc_map.get(vpc_id, '-')
        
        # Availability Zones & Subnets
        azs = []
        subnets = []
        for az in lb.get('AvailabilityZones', []):
            azs.append(az.get('ZoneName', ''))
            subnet_id = az.get('SubnetId', '')
            subnet_name = self.subnet_map.get(subnet_id, '-')
            subnets.append(self.format_name_id(subnet_name, subnet_id))
        
        # Security Groups
        security_groups = []
        for sg_id in lb.get('SecurityGroups', []):
            self._collected_sg_ids.add(sg_id)
            security_groups.append(sg_id)
        
        # Listeners & Rules
        listeners = self._get_listeners(lb_arn)
        
        # Access Logs
        access_logs = self._get_access_logs(lb_arn)
        
        return {
            'name': lb.get('LoadBalancerName', ''),
            'type': lb.get('Type', ''),
            'scheme': lb.get('Scheme', ''),
            'region': self.region,
            'availability_zone': ', '.join(azs),
            'vpc_info': self.format_name_id(vpc_name, vpc_id),
            'subnet_info': ', '.join(subnets),
            'security_group': ', '.join(security_groups) if security_groups else '-',
            'listeners': listeners,
            'access_logs': access_logs
        }
    
    def _get_listeners(self, lb_arn: str) -> list[dict[str, Any]]:
        """리스너 및 규칙 정보를 조회합니다."""
        listeners = []
        
        try:
            response = self.client.describe_listeners(LoadBalancerArn=lb_arn)
            
            for listener in response.get('Listeners', []):
                listener_arn = listener.get('ListenerArn', '')
                
                # 규칙 조회
                rules = self._get_listener_rules(listener_arn)
                
                listeners.append({
                    'protocol': listener.get('Protocol', ''),
                    'port': str(listener.get('Port', '')),
                    'rules': rules
                })
        except Exception as e:
            logger.error(f"Error getting listeners for {lb_arn}: {str(e)}")
        
        return listeners
    
    def _get_listener_rules(self, listener_arn: str) -> list[dict[str, Any]]:
        """리스너 규칙을 조회합니다."""
        rules = []
        
        try:
            response = self.client.describe_rules(ListenerArn=listener_arn)
            
            for rule in response.get('Rules', []):
                priority = rule.get('Priority', '')
                if priority == 'default':
                    priority = 'default'
                
                # Conditions 파싱
                conditions = self._parse_conditions(rule.get('Conditions', []))
                
                # Actions 파싱
                action = self._parse_actions(rule.get('Actions', []))
                
                rules.append({
                    'priority': priority,
                    'conditions': conditions if conditions else '-',
                    'action': action
                })
        except Exception as e:
            logger.error(f"Error getting rules for listener {listener_arn}: {str(e)}")
        
        return rules
    
    def _parse_conditions(self, conditions: list) -> str:
        """조건을 문자열로 파싱합니다."""
        if not conditions:
            return '-'
        
        parts = []
        for cond in conditions:
            field = cond.get('Field', '')
            values = cond.get('Values', [])
            
            if field == 'path-pattern':
                paths = cond.get('PathPatternConfig', {}).get('Values', values)
                parts.append(f"path: '{' or '.join(paths)}'")
            elif field == 'host-header':
                hosts = cond.get('HostHeaderConfig', {}).get('Values', values)
                parts.append(f"host: '{' or '.join(hosts)}'")
            elif field == 'http-header':
                header_config = cond.get('HttpHeaderConfig', {})
                header_name = header_config.get('HttpHeaderName', '')
                header_values = header_config.get('Values', [])
                parts.append(f"header[{header_name}]: '{' or '.join(header_values)}'")
            elif field == 'http-request-method':
                methods = cond.get('HttpRequestMethodConfig', {}).get('Values', values)
                parts.append(f"method: '{' or '.join(methods)}'")
            elif field == 'query-string':
                queries = cond.get('QueryStringConfig', {}).get('Values', [])
                query_parts = [f"{q.get('Key', '')}={q.get('Value', '')}" for q in queries]
                parts.append(f"query: '{', '.join(query_parts)}'")
            elif field == 'source-ip':
                ips = cond.get('SourceIpConfig', {}).get('Values', values)
                parts.append(f"source-ip: '{' or '.join(ips)}'")
        
        return ', AND '.join(parts) if parts else '-'
    
    def _parse_actions(self, actions: list) -> str:
        """액션을 문자열로 파싱합니다."""
        if not actions:
            return '-'
        
        parts = []
        for action in actions:
            action_type = action.get('Type', '')
            
            if action_type == 'forward':
                # Forward to target group(s)
                forward_config = action.get('ForwardConfig', {})
                target_groups = forward_config.get('TargetGroups', [])
                
                if target_groups:
                    tg_parts = []
                    for tg in target_groups:
                        tg_arn = tg.get('TargetGroupArn', '')
                        self._collected_tg_arns.add(tg_arn)
                        tg_name = tg_arn.split('/')[-2] if '/' in tg_arn else tg_arn
                        weight = tg.get('Weight', 100)
                        tg_parts.append(f"Forward to {tg_name}({weight}%)")
                    parts.append(', '.join(tg_parts))
                else:
                    # 단일 대상 그룹
                    tg_arn = action.get('TargetGroupArn', '')
                    self._collected_tg_arns.add(tg_arn)
                    tg_name = tg_arn.split('/')[-2] if '/' in tg_arn else tg_arn
                    parts.append(f"Forward to {tg_name}(100%)")
                    
            elif action_type == 'redirect':
                redirect_config = action.get('RedirectConfig', {})
                protocol = redirect_config.get('Protocol', '')
                port = redirect_config.get('Port', '')
                host = redirect_config.get('Host', '#{host}')
                path = redirect_config.get('Path', '#{path}')
                query = redirect_config.get('Query', '#{query}')
                
                if host == '#{host}' and path == '#{path}':
                    parts.append(f"Redirect {port} Port ({protocol})")
                else:
                    url = f"{protocol.lower()}://{host}:{port}{path}"
                    if query and query != '#{query}':
                        url += f"?{query}"
                    parts.append(f"Redirect {url}")
                    
            elif action_type == 'fixed-response':
                fixed_config = action.get('FixedResponseConfig', {})
                status_code = fixed_config.get('StatusCode', '')
                parts.append(f"Fixed response {status_code}")
                
            elif action_type == 'authenticate-cognito':
                parts.append("Authenticate with Cognito")
                
            elif action_type == 'authenticate-oidc':
                parts.append("Authenticate with OIDC")
        
        return ', '.join(parts) if parts else '-'
    
    def _get_access_logs(self, lb_arn: str) -> str:
        """Access Logs 설정을 조회합니다."""
        try:
            response = self.client.describe_load_balancer_attributes(
                LoadBalancerArn=lb_arn
            )
            
            attributes = {
                attr['Key']: attr['Value']
                for attr in response.get('Attributes', [])
            }
            
            enabled = attributes.get('access_logs.s3.enabled', 'false') == 'true'
            if enabled:
                bucket = attributes.get('access_logs.s3.bucket', '')
                prefix = attributes.get('access_logs.s3.prefix', '')
                if prefix:
                    return f"Enabled, s3://{bucket}/{prefix}"
                return f"Enabled, s3://{bucket}"
            return "Disabled"
            
        except Exception as e:
            logger.error(f"Error getting access logs for {lb_arn}: {str(e)}")
            return "Unknown"
    
    def _build_resource_maps(self):
        """VPC, Subnet ID -> Name 매핑을 구축합니다."""
        try:
            ec2_client = self.session.client('ec2', region_name=self.region)
            
            # VPC
            vpc_response = ec2_client.describe_vpcs()
            for vpc in vpc_response.get('Vpcs', []):
                vpc_id = vpc.get('VpcId', '')
                vpc_name = self.get_name_tag(vpc.get('Tags'))
                self.vpc_map[vpc_id] = vpc_name
            
            # Subnet
            subnet_response = ec2_client.describe_subnets()
            for subnet in subnet_response.get('Subnets', []):
                subnet_id = subnet.get('SubnetId', '')
                subnet_name = self.get_name_tag(subnet.get('Tags'))
                self.subnet_map[subnet_id] = subnet_name
                
        except Exception as e:
            logger.error(f"Error building resource maps: {str(e)}")


class ELBTargetGroupCollector(BaseResourceCollector):
    """ELB 대상 그룹 리소스 수집기"""
    
    SERVICE_NAME = "elbv2"
    RESOURCE_TYPE = "elb-tg"
    
    def __init__(
        self,
        session,
        region,
        target_tg_arns: set = None
    ):
        """
        ELBTargetGroupCollector 초기화
        
        Args:
            session: boto3 세션
            region: AWS 리전
            target_tg_arns: 수집할 Target Group ARN 집합 (ELB에 연결된 TG만)
        """
        super().__init__(session, region)
        self.target_tg_arns = target_tg_arns
    
    def collect(self) -> list[dict[str, Any]]:
        """ELB에 연결된 대상 그룹을 수집합니다."""
        logger.info(f"Collecting ELB Target Groups in {self.region}")
        
        try:
            target_groups = []
            
            if not self.target_tg_arns:
                logger.info(f"No target groups to collect in {self.region}")
                return []
            
            # 대상 그룹 정보 조회
            # ARN이 많으면 배치로 나눔 (최대 20개씩)
            tg_arns_list = list(self.target_tg_arns)
            batch_size = 20
            
            for i in range(0, len(tg_arns_list), batch_size):
                batch = tg_arns_list[i:i+batch_size]
                try:
                    response = self.client.describe_target_groups(TargetGroupArns=batch)
                    
                    for tg in response.get('TargetGroups', []):
                        tg_data = self._parse_target_group(tg)
                        target_groups.append(tg_data)
                except Exception as e:
                    logger.error(f"Error describing target groups batch: {str(e)}")
            
            logger.info(f"Collected {len(target_groups)} ELB Target Groups in {self.region}")
            return target_groups
            
        except Exception as e:
            logger.error(f"Error collecting ELB Target Groups in {self.region}: {str(e)}")
            return []
    
    def _parse_target_group(self, tg: dict) -> dict[str, Any]:
        """대상 그룹 정보를 파싱합니다."""
        tg_arn = tg.get('TargetGroupArn', '')
        protocol = tg.get('Protocol', '')
        port = tg.get('Port', '')
        target_type = tg.get('TargetType', '')
        
        # 대상 조회
        targets = self._get_targets(tg_arn, target_type)
        
        # Health Check
        health_check = self._format_health_check(tg)
        
        # Stickiness
        stickiness = self._get_stickiness(tg_arn)
        
        return {
            'name': tg.get('TargetGroupName', ''),
            'protocol_port': f"{protocol}:{port}",
            'target_type': target_type,
            'targets': targets,
            'health_check': health_check,
            'stickiness': stickiness,
            'region': self.region
        }
    
    def _get_targets(self, tg_arn: str, target_type: str) -> list[dict[str, Any]]:
        """대상 그룹의 대상을 조회합니다."""
        targets = []
        
        try:
            response = self.client.describe_target_health(TargetGroupArn=tg_arn)
            
            for target in response.get('TargetHealthDescriptions', []):
                target_info = target.get('Target', {})
                target_id = target_info.get('Id', '')
                az = target_info.get('AvailabilityZone', '-') or '-'
                
                # target 필드에 id/ip 통합 (target_type에 따라 표시 형식만 다름)
                targets.append({
                    'target': target_id,
                    'availability_zone': az
                })
        except Exception as e:
            logger.error(f"Error getting targets for {tg_arn}: {str(e)}")
        
        return targets
    
    def _format_health_check(self, tg: dict) -> str:
        """Health Check 정보를 포맷합니다."""
        protocol = tg.get('HealthCheckProtocol', '')
        port = tg.get('HealthCheckPort', 'traffic-port')
        path = tg.get('HealthCheckPath', '')
        matcher = tg.get('Matcher', {})
        http_code = matcher.get('HttpCode', '200')
        
        # traffic-port인 경우 실제 포트로 변경
        if port == 'traffic-port':
            port = str(tg.get('Port', 'traffic-port'))
        
        if path:
            return f"{protocol}:{port} '{path}' ({http_code} OK)"
        return f"{protocol}:{port} ({http_code} OK)"
    
    def _get_stickiness(self, tg_arn: str) -> str:
        """Stickiness 설정을 조회합니다."""
        try:
            response = self.client.describe_target_group_attributes(
                TargetGroupArn=tg_arn
            )
            
            attributes = {
                attr['Key']: attr['Value']
                for attr in response.get('Attributes', [])
            }
            
            enabled = attributes.get('stickiness.enabled', 'false') == 'true'
            return "Enabled" if enabled else "Disabled"
            
        except Exception as e:
            logger.error(f"Error getting stickiness for {tg_arn}: {str(e)}")
            return "Unknown"


class ELBSecurityGroupCollector(BaseResourceCollector):
    """ELB용 Security Group 리소스 수집기"""
    
    SERVICE_NAME = "ec2"
    RESOURCE_TYPE = "elb-sg"
    
    def __init__(self, session, region, vpc_map: dict[str, str] = None, target_sg_ids: set = None):
        """
        ELBSecurityGroupCollector 초기화
        
        Args:
            session: boto3 세션
            region: AWS 리전
            vpc_map: VPC ID -> VPC Name 매핑
            target_sg_ids: 수집할 Security Group ID 집합 (ELB에 연결된 SG만)
        """
        super().__init__(session, region)
        self.vpc_map = vpc_map or {}
        self.target_sg_ids = target_sg_ids
    
    def collect(self) -> list[dict[str, Any]]:
        """ELB에 연결된 Security Group을 수집합니다."""
        logger.info(f"Collecting ELB Security Groups in {self.region}")
        
        try:
            if not self.target_sg_ids:
                logger.info(f"No security groups to collect in {self.region}")
                return []
            
            # VPC 맵이 없으면 먼저 조회
            if not self.vpc_map:
                self._build_vpc_map()
            
            # 대상 SG만 조회
            response = self.client.describe_security_groups(
                GroupIds=list(self.target_sg_ids)
            )
            
            security_groups = []
            
            for sg in response.get('SecurityGroups', []):
                sg_data = self._parse_security_group(sg)
                security_groups.append(sg_data)
            
            logger.info(f"Collected {len(security_groups)} ELB Security Groups in {self.region}")
            return security_groups
            
        except Exception as e:
            logger.error(f"Error collecting ELB Security Groups in {self.region}: {str(e)}")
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
