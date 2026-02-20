"""
Excel Writer 모듈

JSON 데이터를 Excel 템플릿에 맞게 변환합니다.
"""

import logging
import os
from pathlib import Path
from typing import Any, Optional
from copy import copy
from openpyxl import load_workbook
from openpyxl.worksheet.worksheet import Worksheet
from openpyxl.cell import Cell
from openpyxl.styles import Alignment, Border, Side
from openpyxl.utils import get_column_letter

logger = logging.getLogger(__name__)

# 기본 테두리 스타일
THIN_BORDER = Border(
    left=Side(style='thin'),
    right=Side(style='thin'),
    top=Side(style='thin'),
    bottom=Side(style='thin')
)

# 기본 가운데 정렬
CENTER_ALIGNMENT = Alignment(
    horizontal='center',
    vertical='center',
    wrap_text=True
)


class ExcelWriter:
    """
    Excel Writer
    
    JSON 데이터를 Excel 템플릿에 맞게 작성합니다.
    - 배열 데이터는 여러 행에 걸쳐 작성
    - 배열이 아닌 필드는 병합 처리
    - 첫 번째 열에 순번(No.) 추가
    """
    
    # 시트별 섹션 정보
    SHEET_SECTIONS = {
        'VPC': {
            'vpc': {
                'marker': '○ VPC 설정',
                'offset': 2,  # 마커에서 2행 뒤부터 시작
                'columns': ['name', 'id', 'cidr', 'region'],
                'array_fields': []
            },
            'subnet': {
                'marker': '○ Subnet 설정',
                'offset': 2,
                'columns': ['name', 'vpc_info', 'id', 'cidr', 'subnet_type', 'region', 'availability_zone'],
                'array_fields': []
            },
            'route': {
                'marker': '○ Route Table',
                'offset': 2,
                'columns': ['name', 'vpc_info', 'id', 'associate_subnet', 'route.destination', 'route.target', 'region'],
                'array_fields': ['route']
            }
        },
        'EC2': {
            'ec2': {
                'marker': '○ EC2',
                'offset': 3,  # 마커에서 3행 뒤부터 시작
                'columns': [
                    'name', 'id', 'state', 'instance_type', 'region', 'availability_zone',
                    'vpc_info', 'subnet_info', 'public_ip', 'private_ip', 'security_group',
                    'iam_role', 'key_pair', 'ami_id', 'platform',
                    'volumes.volume_id', 'volumes.volume_type', 'volumes.volume_size',
                    'launch_time', 'detailed_monitoring'
                ],
                'array_fields': ['volumes']
            },
            'ec2-sg': {
                'marker': '○ 보안 그룹(Security Group/Inbound)',
                'offset': 2,
                'columns': [
                    'name', 'id', 'vpc_info',
                    'inbound_rules.protocol', 'inbound_rules.port_range',
                    'inbound_rules.sources.source', 'inbound_rules.sources.description',
                    'region'
                ],
                'array_fields': ['inbound_rules', 'inbound_rules.sources']
            }
        },
        'ELB': {
            'elb': {
                'marker': '○ ELB 구성 정보',
                'offset': 3,  # 마커에서 3행 뒤부터 시작
                'columns': [
                    'name', 'type', 'scheme', 'region', 'availability_zone',
                    'vpc_info', 'subnet_info', 'security_group',
                    'listeners.protocol', 'listeners.port',
                    'listeners.rules.priority', 'listeners.rules.conditions', 'listeners.rules.action',
                    'access_logs'
                ],
                'array_fields': ['listeners', 'listeners.rules']
            },
            'elb-tg': {
                'marker': '○ 대상 그룹 구성 정보',
                'offset': 2,
                'columns': [
                    'name', 'protocol_port', 'target_type',
                    'targets.target', 'targets.availability_zone',
                    'health_check', 'stickiness', 'region'
                ],
                'array_fields': ['targets']
            },
            'elb-sg': {
                'marker': '○ 보안 그룹(Security Group/Inbound)',
                'offset': 2,
                'columns': [
                    'name', 'id', 'vpc_info',
                    'inbound_rules.protocol', 'inbound_rules.port_range',
                    'inbound_rules.sources.source', 'inbound_rules.sources.description',
                    'region'
                ],
                'array_fields': ['inbound_rules', 'inbound_rules.sources']
            }
        }
    }
    
    # 시트 내 섹션 순서 (행 삽입 시 이후 섹션 위치 업데이트용)
    SECTION_ORDER = {
        'VPC': ['vpc', 'subnet', 'route'],
        'EC2': ['ec2', 'ec2-sg'],
        'ELB': ['elb', 'elb-tg', 'elb-sg']
    }
    
    def __init__(self, template_path: Optional[str] = None):
        """
        ExcelWriter 초기화
        
        Args:
            template_path: 템플릿 파일 경로 (None이면 기본 경로 사용)
        """
        if template_path is None:
            # 기본 템플릿 경로
            template_path = Path(__file__).parent / 'template.xlsx'
        
        self.template_path = Path(template_path)
        
        if not self.template_path.exists():
            raise FileNotFoundError(f"Template file not found: {self.template_path}")
        
        self.workbook = None
        self._section_positions = {}  # 섹션별 시작 위치 캐시
        self._column_widths = {}  # 시트별 열 너비 추적: {sheet_name: {col: max_width}}
    
    def load_template(self):
        """템플릿 파일을 로드합니다."""
        logger.info(f"Loading template: {self.template_path}")
        self.workbook = load_workbook(self.template_path)
        self._find_section_positions()
    
    def _find_section_positions(self):
        """각 시트에서 섹션 마커의 위치를 찾습니다."""
        for sheet_name, sections in self.SHEET_SECTIONS.items():
            if sheet_name not in self.workbook.sheetnames:
                logger.warning(f"Sheet '{sheet_name}' not found in template")
                continue
            
            ws = self.workbook[sheet_name]
            
            for section_key, section_info in sections.items():
                marker = section_info['marker']
                position = self._find_marker_position(ws, marker)
                
                if position:
                    row, col = position
                    start_row = row + section_info['offset']
                    self._section_positions[(sheet_name, section_key)] = {
                        'marker_row': row,
                        'marker_col': col,
                        'start_row': start_row,
                        'start_col': col
                    }
                    logger.info(f"Found section '{section_key}' in sheet '{sheet_name}' at row {start_row}")
                else:
                    logger.warning(f"Marker '{marker}' not found in sheet '{sheet_name}'")
    
    def _find_marker_position(self, ws: Worksheet, marker: str) -> Optional[tuple[int, int]]:
        """워크시트에서 마커 텍스트의 위치를 찾습니다."""
        for row in ws.iter_rows():
            for cell in row:
                if cell.value and marker in str(cell.value):
                    return (cell.row, cell.column)
        return None
    
    def write_data(self, data: dict[str, list[dict[str, Any]]]):
        """
        데이터를 Excel에 작성합니다.
        
        Args:
            data: 리소스 타입별 데이터 딕셔너리
        """
        if self.workbook is None:
            self.load_template()
        
        # 시트별로 데이터가 있는지 확인하고 처리
        sheets_to_delete = []
        
        # VPC 시트 작성
        if 'VPC' in self.workbook.sheetnames:
            ws = self.workbook['VPC']
            vpc_data = data.get('vpc', [])
            subnet_data = data.get('subnet', [])
            route_data = data.get('route', [])
            
            # 데이터가 있는 섹션만 작성, 없으면 섹션 삭제
            if vpc_data:
                self._write_section(ws, 'VPC', 'vpc', vpc_data)
            else:
                self._delete_section(ws, 'VPC', 'vpc')
            
            if subnet_data:
                self._write_section(ws, 'VPC', 'subnet', subnet_data)
            else:
                self._delete_section(ws, 'VPC', 'subnet')
            
            if route_data:
                self._write_section(ws, 'VPC', 'route', route_data)
            else:
                self._delete_section(ws, 'VPC', 'route')
            
            # 모든 섹션에 데이터가 없으면 시트 삭제 예정
            if not vpc_data and not subnet_data and not route_data:
                sheets_to_delete.append('VPC')
        
        # EC2 시트 작성
        if 'EC2' in self.workbook.sheetnames:
            ws = self.workbook['EC2']
            ec2_data = data.get('ec2', [])
            ec2_sg_data = data.get('ec2-sg', [])
            
            if ec2_data:
                self._write_section(ws, 'EC2', 'ec2', ec2_data)
            else:
                self._delete_section(ws, 'EC2', 'ec2')
            
            if ec2_sg_data:
                self._write_section(ws, 'EC2', 'ec2-sg', ec2_sg_data)
            else:
                self._delete_section(ws, 'EC2', 'ec2-sg')
            
            if not ec2_data and not ec2_sg_data:
                sheets_to_delete.append('EC2')
        
        # ELB 시트 작성
        if 'ELB' in self.workbook.sheetnames:
            ws = self.workbook['ELB']
            elb_data = data.get('elb', [])
            elb_tg_data = data.get('elb-tg', [])
            elb_sg_data = data.get('elb-sg', [])
            
            if elb_data:
                self._write_section(ws, 'ELB', 'elb', elb_data)
            else:
                self._delete_section(ws, 'ELB', 'elb')
            
            if elb_tg_data:
                self._write_section(ws, 'ELB', 'elb-tg', elb_tg_data)
            else:
                self._delete_section(ws, 'ELB', 'elb-tg')
            
            if elb_sg_data:
                self._write_section(ws, 'ELB', 'elb-sg', elb_sg_data)
            else:
                self._delete_section(ws, 'ELB', 'elb-sg')
            
            if not elb_data and not elb_tg_data and not elb_sg_data:
                sheets_to_delete.append('ELB')
        
        # 데이터가 없는 시트 삭제
        for sheet_name in sheets_to_delete:
            if sheet_name in self.workbook.sheetnames:
                del self.workbook[sheet_name]
                logger.info(f"Deleted empty sheet: {sheet_name}")
    
    def _calculate_total_rows_needed(
        self,
        resources: list[dict[str, Any]],
        array_fields: list[str]
    ) -> int:
        """모든 리소스가 필요로 하는 총 행 수를 계산합니다."""
        total = 0
        for resource in resources:
            row_count = self._calculate_row_count(resource, array_fields)
            total += max(1, row_count)
        return total
    
    def _update_section_positions_after_insert(
        self,
        sheet_name: str,
        current_section: str,
        inserted_rows: int
    ):
        """행 삽입 후 이후 섹션들의 위치를 업데이트합니다."""
        if sheet_name not in self.SECTION_ORDER:
            return
        
        section_order = self.SECTION_ORDER[sheet_name]
        current_idx = section_order.index(current_section) if current_section in section_order else -1
        
        # 현재 섹션 이후의 모든 섹션 위치 업데이트
        for section_key in section_order[current_idx + 1:]:
            position_key = (sheet_name, section_key)
            if position_key in self._section_positions:
                self._section_positions[position_key]['marker_row'] += inserted_rows
                self._section_positions[position_key]['start_row'] += inserted_rows
                logger.debug(f"Updated section '{section_key}' position by +{inserted_rows} rows")
    
    def _delete_section(
        self,
        ws: Worksheet,
        sheet_name: str,
        section_key: str
    ):
        """데이터가 없는 섹션 영역을 삭제합니다."""
        position_key = (sheet_name, section_key)
        
        if position_key not in self._section_positions:
            logger.warning(f"Section position not found for deletion: {position_key}")
            return
        
        position = self._section_positions[position_key]
        section_info = self.SHEET_SECTIONS[sheet_name][section_key]
        
        marker_row = position['marker_row']
        
        # 다음 섹션의 마커 행 찾기 (또는 시트 끝)
        section_order = self.SECTION_ORDER.get(sheet_name, [])
        current_idx = section_order.index(section_key) if section_key in section_order else -1
        
        next_section_row = None
        if current_idx >= 0 and current_idx < len(section_order) - 1:
            next_section_key = section_order[current_idx + 1]
            next_position_key = (sheet_name, next_section_key)
            if next_position_key in self._section_positions:
                next_section_row = self._section_positions[next_position_key]['marker_row']
        
        # 삭제할 행 범위 계산
        if next_section_row:
            # 마커 행부터 다음 섹션 마커 행 전까지 삭제
            rows_to_delete = next_section_row - marker_row
            end_row = next_section_row - 1
        else:
            # 마지막 섹션인 경우: 마커 행 + offset + 1행 (기본 템플릿 행)
            rows_to_delete = section_info['offset'] + 1
            end_row = marker_row + rows_to_delete - 1
        
        if rows_to_delete > 0:
            logger.info(f"Deleting empty section '{section_key}' rows {marker_row} to {end_row}")
            ws.delete_rows(marker_row, rows_to_delete)
            
            # 이후 섹션들의 위치 업데이트 (삭제했으므로 음수)
            self._update_section_positions_after_delete(sheet_name, section_key, rows_to_delete)
    
    def _update_section_positions_after_delete(
        self,
        sheet_name: str,
        deleted_section: str,
        deleted_rows: int
    ):
        """행 삭제 후 이후 섹션들의 위치를 업데이트합니다."""
        if sheet_name not in self.SECTION_ORDER:
            return
        
        section_order = self.SECTION_ORDER[sheet_name]
        current_idx = section_order.index(deleted_section) if deleted_section in section_order else -1
        
        # 삭제된 섹션 이후의 모든 섹션 위치 업데이트
        for section_key in section_order[current_idx + 1:]:
            position_key = (sheet_name, section_key)
            if position_key in self._section_positions:
                self._section_positions[position_key]['marker_row'] -= deleted_rows
                self._section_positions[position_key]['start_row'] -= deleted_rows
                logger.debug(f"Updated section '{section_key}' position by -{deleted_rows} rows")
    
    def _write_section(
        self,
        ws: Worksheet,
        sheet_name: str,
        section_key: str,
        resources: list[dict[str, Any]]
    ):
        """섹션에 리소스 데이터를 작성합니다."""
        position_key = (sheet_name, section_key)
        
        if position_key not in self._section_positions:
            logger.warning(f"Section position not found: {position_key}")
            return
        
        if not resources:
            logger.info(f"No resources to write for section '{section_key}'")
            return
        
        position = self._section_positions[position_key]
        section_info = self.SHEET_SECTIONS[sheet_name][section_key]
        
        start_row = position['start_row']
        start_col = position['start_col']
        columns = section_info['columns']
        array_fields = section_info['array_fields']
        
        logger.info(f"Writing {len(resources)} resources to section '{section_key}' starting at row {start_row}")
        
        # 1. 필요한 총 행 수 계산
        total_rows_needed = self._calculate_total_rows_needed(resources, array_fields)
        
        # 2. 행 삽입 (템플릿에 기본 1행은 있다고 가정하므로 -1)
        rows_to_insert = total_rows_needed - 1
        if rows_to_insert > 0:
            # start_row 다음에 행 삽입 (기존 행 아래로 밀기)
            ws.insert_rows(start_row + 1, rows_to_insert)
            logger.debug(f"Inserted {rows_to_insert} rows at row {start_row + 1}")
            
            # 이후 섹션들의 위치 업데이트
            self._update_section_positions_after_insert(sheet_name, section_key, rows_to_insert)
        
        # 3. 템플릿 행 스타일 복사용
        template_row = start_row
        
        # 4. 데이터 작성
        current_row = start_row
        resource_number = 1
        
        for resource in resources:
            # 이 리소스가 차지할 행 수 계산
            row_count = self._calculate_row_count(resource, array_fields)
            if row_count == 0:
                row_count = 1
            
            # 데이터 작성 (넘버링 포함)
            self._write_resource_rows(
                ws, current_row, start_col,
                resource, columns, array_fields, row_count,
                template_row, resource_number
            )
            
            # 다음 리소스의 시작 행
            current_row += row_count
            resource_number += 1
    
    def _calculate_row_count(
        self,
        resource: dict[str, Any],
        array_fields: list[str]
    ) -> int:
        """리소스가 차지할 행 수를 계산합니다."""
        if not array_fields:
            return 1
        
        max_rows = 1
        
        for field_path in array_fields:
            parts = field_path.split('.')
            value = resource
            
            for part in parts:
                if isinstance(value, dict):
                    value = value.get(part, [])
                elif isinstance(value, list):
                    # 리스트의 각 요소에서 필드를 추출하여 총 개수 계산
                    total = 0
                    for item in value:
                        if isinstance(item, dict) and part in item:
                            sub_value = item[part]
                            if isinstance(sub_value, list):
                                total += len(sub_value)
                            else:
                                total += 1
                        else:
                            total += 1
                    value = total
                    break
                else:
                    value = []
                    break
            
            if isinstance(value, list):
                # 중첩 배열 처리
                count = self._count_nested_array(value, field_path, array_fields)
                max_rows = max(max_rows, count)
            elif isinstance(value, int):
                max_rows = max(max_rows, value)
        
        return max_rows
    
    def _count_nested_array(
        self,
        arr: list,
        field_path: str,
        array_fields: list[str]
    ) -> int:
        """중첩 배열의 총 행 수를 계산합니다."""
        if not arr:
            return 0
        
        total = 0
        
        # 하위 배열 필드 찾기
        nested_field = None
        for af in array_fields:
            if af.startswith(field_path + '.') and af != field_path:
                nested_field = af[len(field_path) + 1:]
                break
        
        for item in arr:
            if nested_field and isinstance(item, dict) and nested_field in item:
                nested_arr = item[nested_field]
                if isinstance(nested_arr, list):
                    total += max(1, len(nested_arr))
                else:
                    total += 1
            else:
                total += 1
        
        return total
    
    def _write_resource_rows(
        self,
        ws: Worksheet,
        start_row: int,
        start_col: int,
        resource: dict[str, Any],
        columns: list[str],
        array_fields: list[str],
        row_count: int,
        template_row: int,
        resource_number: int
    ):
        """리소스 데이터를 행들에 작성합니다."""
        sheet_name = ws.title
        
        # 배열 데이터 전개 (상위 배열 그룹 정보 포함)
        expanded_data, parent_groups = self._expand_arrays(resource, array_fields)
        
        for row_idx, row_data in enumerate(expanded_data):
            current_row = start_row + row_idx
            
            # 첫 번째 열: 넘버링 (No.)
            number_cell = ws.cell(row=current_row, column=start_col)
            if row_idx == 0:
                # 리소스의 첫 번째 행에만 번호 입력
                number_cell.value = resource_number
            else:
                # 나머지 행은 빈 값 (나중에 병합됨)
                number_cell.value = None
            
            # 스타일 적용: 가운데 정렬 + 테두리
            self._apply_cell_style(number_cell)
            self._update_column_width(sheet_name, start_col, number_cell.value)
            
            # 데이터 열들 (start_col + 1부터 시작)
            for col_idx, col_name in enumerate(columns):
                col = start_col + 1 + col_idx
                cell = ws.cell(row=current_row, column=col)
                
                # 값 가져오기
                value = self._get_nested_value(row_data, col_name)
                cell.value = value if value is not None else '-'
                
                # 스타일 적용: 가운데 정렬 + 테두리
                self._apply_cell_style(cell)
                self._update_column_width(sheet_name, col, cell.value)
        
        # 병합 처리
        if row_count > 1:
            # 넘버링 열 병합
            try:
                ws.merge_cells(
                    start_row=start_row,
                    start_column=start_col,
                    end_row=start_row + row_count - 1,
                    end_column=start_col
                )
                number_cell = ws.cell(row=start_row, column=start_col)
                number_cell.alignment = CENTER_ALIGNMENT
            except Exception as e:
                logger.debug(f"Could not merge number cells: {e}")
            
            # 배열이 아닌 필드 병합
            self._merge_non_array_cells(
                ws, start_row, start_col + 1, columns, array_fields, row_count
            )
            
            # 상위 배열 필드 병합 (중첩 배열이 있는 경우)
            if parent_groups:
                self._merge_parent_array_cells(
                    ws, start_row, start_col + 1, columns, array_fields, parent_groups
                )
    
    def _expand_arrays(
        self,
        resource: dict[str, Any],
        array_fields: list[str]
    ) -> tuple[list[dict[str, Any]], list[tuple[int, int]]]:
        """
        배열 필드를 전개하여 행 데이터 목록을 만듭니다.
        
        Returns:
            tuple: (전개된 행 데이터 목록, 상위 배열 그룹 정보 [(start_idx, count), ...])
        """
        if not array_fields:
            return [resource], []
        
        # 최상위 배열 필드 찾기
        top_level_arrays = [f for f in array_fields if '.' not in f]
        
        if not top_level_arrays:
            return [resource], []
        
        # 첫 번째 최상위 배열 필드로 전개
        primary_array_field = top_level_arrays[0]
        primary_array = resource.get(primary_array_field, [])
        
        if not primary_array or not isinstance(primary_array, list):
            return [resource], []
        
        # 중첩 배열 필드 찾기
        nested_fields = [f for f in array_fields if f.startswith(primary_array_field + '.')]
        
        expanded = []
        parent_groups = []  # [(start_idx, count), ...]
        
        for item in primary_array:
            group_start = len(expanded)
            group_count = 0
            
            if nested_fields:
                # 중첩 배열이 있는 경우
                nested_field_name = nested_fields[0].split('.')[1]
                nested_array = item.get(nested_field_name, []) if isinstance(item, dict) else []
                
                if nested_array and isinstance(nested_array, list):
                    for nested_item in nested_array:
                        row = dict(resource)
                        row[primary_array_field] = item
                        row[f'{primary_array_field}.{nested_field_name}'] = nested_item
                        expanded.append(row)
                        group_count += 1
                else:
                    row = dict(resource)
                    row[primary_array_field] = item
                    expanded.append(row)
                    group_count += 1
            else:
                row = dict(resource)
                row[primary_array_field] = item
                expanded.append(row)
                group_count += 1
            
            if group_count > 0:
                parent_groups.append((group_start, group_count))
        
        return (expanded if expanded else [resource], parent_groups)
    
    def _get_nested_value(self, data: dict[str, Any], path: str) -> Any:
        """중첩 경로에서 값을 가져옵니다."""
        parts = path.split('.')
        
        # 가장 긴 매칭 경로부터 찾기 (예: 'inbound_rules.sources' > 'inbound_rules')
        if isinstance(data, dict):
            for i in range(len(parts), 0, -1):
                check_path = '.'.join(parts[:i])
                if check_path in data:
                    value = data[check_path]
                    # 남은 경로 처리
                    remaining_parts = parts[i:]
                    if remaining_parts:
                        for part in remaining_parts:
                            if isinstance(value, dict):
                                value = value.get(part)
                            elif isinstance(value, list) and value:
                                if isinstance(value[0], dict):
                                    value = value[0].get(part)
                                else:
                                    return None
                            else:
                                return None
                    return value
        
        # 기본 경로 탐색
        value = data
        for part in parts:
            if isinstance(value, dict):
                value = value.get(part)
            elif isinstance(value, list) and value:
                if isinstance(value[0], dict):
                    value = value[0].get(part)
                else:
                    return None
            else:
                return None
        
        return value
    
    def _apply_cell_style(self, cell: Cell):
        """셀에 기본 스타일을 적용합니다 (가운데 정렬 + 테두리)."""
        try:
            cell.alignment = CENTER_ALIGNMENT
            cell.border = THIN_BORDER
        except Exception as e:
            logger.debug(f"Could not apply cell style: {e}")
    
    def _update_column_width(self, sheet_name: str, col: int, value: Any):
        """열 너비를 업데이트합니다 (값의 길이 기준)."""
        if sheet_name not in self._column_widths:
            self._column_widths[sheet_name] = {}
        
        if value is None:
            return
        
        # 값의 길이 계산 (한글은 2배로 계산)
        str_value = str(value)
        width = 0
        for char in str_value:
            if ord(char) > 127:  # 한글 등 비ASCII 문자
                width += 2
            else:
                width += 1
        
        # 약간의 여백 추가
        width += 2
        
        # 최대 너비 제한
        width = min(width, 50)
        
        # 기존 너비와 비교하여 더 큰 값 저장
        current_width = self._column_widths[sheet_name].get(col, 0)
        if width > current_width:
            self._column_widths[sheet_name][col] = width
    
    def _adjust_column_widths(self):
        """모든 시트의 열 너비를 조정합니다."""
        for sheet_name, col_widths in self._column_widths.items():
            if sheet_name not in self.workbook.sheetnames:
                continue
            
            ws = self.workbook[sheet_name]
            
            for col, width in col_widths.items():
                col_letter = get_column_letter(col)
                
                # 현재 열 너비 조회
                current_width = ws.column_dimensions[col_letter].width or 8.43  # 기본값
                
                # 필요한 너비가 더 크면 조정
                if width > current_width:
                    ws.column_dimensions[col_letter].width = width
                    logger.debug(f"Adjusted column {col_letter} width to {width} in sheet '{sheet_name}'")
    
    def _merge_non_array_cells(
        self,
        ws: Worksheet,
        start_row: int,
        start_col: int,
        columns: list[str],
        array_fields: list[str],
        row_count: int
    ):
        """배열이 아닌 필드의 셀을 병합합니다."""
        for col_idx, col_name in enumerate(columns):
            # 배열 필드인지 확인
            is_array_field = any(
                col_name.startswith(af) or col_name.startswith(af + '.')
                for af in array_fields
            )
            
            if not is_array_field and row_count > 1:
                # 병합
                col = start_col + col_idx
                try:
                    ws.merge_cells(
                        start_row=start_row,
                        start_column=col,
                        end_row=start_row + row_count - 1,
                        end_column=col
                    )
                    # 병합된 셀 정렬 (가운데 정렬)
                    cell = ws.cell(row=start_row, column=col)
                    cell.alignment = CENTER_ALIGNMENT
                except Exception as e:
                    logger.debug(f"Could not merge cells at row {start_row}, col {col}: {e}")
    
    def _merge_parent_array_cells(
        self,
        ws: Worksheet,
        start_row: int,
        start_col: int,
        columns: list[str],
        array_fields: list[str],
        parent_groups: list[tuple[int, int]]
    ):
        """
        상위 배열 필드의 셀을 그룹별로 병합합니다.
        
        예: inbound_rules.protocol, inbound_rules.port_range 등을 
            같은 inbound_rules 항목에 속하는 행들끼리 병합
        """
        # 중첩 배열 필드 찾기 (예: 'inbound_rules.sources')
        nested_array_fields = [f for f in array_fields if '.' in f]
        if not nested_array_fields:
            return
        
        # 최상위 배열 필드 (예: 'inbound_rules')
        top_level_arrays = [f for f in array_fields if '.' not in f]
        if not top_level_arrays:
            return
        
        primary_array_field = top_level_arrays[0]
        
        for col_idx, col_name in enumerate(columns):
            # 상위 배열 필드인지 확인 (예: inbound_rules.protocol)
            # - primary_array_field로 시작하고
            # - nested_array_fields로 시작하지 않아야 함
            is_parent_array_field = (
                col_name.startswith(primary_array_field + '.') and
                not any(col_name.startswith(nf + '.') or col_name == nf for nf in nested_array_fields)
            )
            
            # 또한 상위 배열 필드 자체 (중첩 필드의 부모)인지도 확인
            # 예: 'inbound_rules.protocol'은 'inbound_rules.sources'의 형제이므로 병합 대상
            if is_parent_array_field:
                col = start_col + col_idx
                
                for group_start, group_count in parent_groups:
                    if group_count > 1:
                        actual_start_row = start_row + group_start
                        try:
                            ws.merge_cells(
                                start_row=actual_start_row,
                                start_column=col,
                                end_row=actual_start_row + group_count - 1,
                                end_column=col
                            )
                            cell = ws.cell(row=actual_start_row, column=col)
                            cell.alignment = CENTER_ALIGNMENT
                        except Exception as e:
                            logger.debug(f"Could not merge parent array cells at row {actual_start_row}, col {col}: {e}")
    
    def save(self, output_path: str):
        """Excel 파일을 저장합니다."""
        if self.workbook is None:
            raise ValueError("Workbook not loaded")
        
        # 열 너비 조정
        self._adjust_column_widths()
        
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        
        self.workbook.save(output_path)
        logger.info(f"Excel file saved: {output_path}")
    
    def close(self):
        """워크북을 닫습니다."""
        if self.workbook:
            self.workbook.close()
            self.workbook = None
