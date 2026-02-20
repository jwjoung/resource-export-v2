#!/usr/bin/env python3
"""
리소스 수집기 로컬 테스트 스크립트

사용법:
    # Cross-Account Assume Role 사용 (권장)
    python scripts/test_collector.py --account-id 173511386181 --regions ap-northeast-2
    
    # 로컬 프로필 사용 (직접 접근 권한이 있는 경우)
    python scripts/test_collector.py --account-id 123456789012 --profile my-profile --local
    
    # 특정 날짜 이후 리소스만 수집
    python scripts/test_collector.py --account-id 173511386181 --since-date 2025-01-01
"""

import sys
import os
import argparse
import logging
import json
from pathlib import Path
from datetime import datetime, timezone, timedelta

# 프로젝트 루트를 path에 추가
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

import boto3
from shared.resource_collector import ResourceCollector
from shared.excel_writer import ExcelWriter

# 로깅 설정
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# KST 타임존 (UTC+9)
KST = timezone(timedelta(hours=9))


def create_cross_account_session(account_id: str) -> tuple:
    """
    Cross-Account Assume Role을 통해 대상 계정 세션을 생성합니다.
    
    Args:
        account_id: 대상 AWS 계정 ID
    
    Returns:
        (boto3.Session, account_name) 튜플
    """
    from shared.session_manager import session_manager
    
    logger.info(f"Creating Cross-Account session for account {account_id}")
    
    # Session Manager를 통해 대상 계정에 Assume Role
    session_pair = session_manager.create_session_for_account(
        account_id=account_id,
        session_name='LocalTestSession'
    )
    
    logger.info(f"Session created for: {session_pair.account_info.account_name}")
    logger.info(f"Assume role type: {session_pair.account_info.assume_role_type}")
    
    return session_pair.resource_session, session_pair.account_info.account_name


def create_local_session(profile: str = None) -> tuple:
    """
    로컬 프로필을 사용하여 세션을 생성합니다.
    
    Args:
        profile: AWS 프로필 이름
    
    Returns:
        (boto3.Session, account_name) 튜플
    """
    if profile:
        session = boto3.Session(profile_name=profile)
    else:
        session = boto3.Session()
    
    # 현재 계정 정보 확인
    sts = session.client('sts')
    identity = sts.get_caller_identity()
    account_id = identity['Account']
    
    return session, f"local-{account_id}"


def main():
    parser = argparse.ArgumentParser(description='리소스 수집기 로컬 테스트')
    parser.add_argument(
        '--account-id',
        required=True,
        help='AWS 계정 ID'
    )
    parser.add_argument(
        '--profile',
        default=None,
        help='AWS 프로필 이름 (--local 옵션과 함께 사용)'
    )
    parser.add_argument(
        '--local',
        action='store_true',
        help='로컬 프로필 사용 (Cross-Account Assume Role 대신)'
    )
    parser.add_argument(
        '--regions',
        default='ap-northeast-2',
        help='수집할 리전 목록 (쉼표 구분, 기본: ap-northeast-2)'
    )
    parser.add_argument(
        '--region-workers',
        type=int,
        default=3,
        help='리전별 병렬 워커 수 (기본: 3)'
    )
    parser.add_argument(
        '--resource-workers',
        type=int,
        default=2,
        help='리소스별 병렬 워커 수 (기본: 2)'
    )
    parser.add_argument(
        '--since-date',
        default=None,
        help='이 날짜 이후 생성된 리소스만 수집 (형식: YYYY-MM-DD, 예: 2025-01-01)'
    )
    parser.add_argument(
        '--xlsx',
        action='store_true',
        help='Excel 파일 생성 (template.xlsx 기반)'
    )
    parser.add_argument(
        '--debug',
        action='store_true',
        help='디버그 로그 출력'
    )
    
    args = parser.parse_args()
    
    # 디버그 모드
    if args.debug:
        logging.getLogger().setLevel(logging.DEBUG)
        logging.getLogger('shared').setLevel(logging.DEBUG)
    
    # 리전 파싱
    regions = [r.strip() for r in args.regions.split(',')]
    
    # since_date 파싱
    since_datetime = None
    if args.since_date:
        try:
            # YYYY-MM-DD 형식 파싱 후 KST 00:00:00으로 설정
            date_obj = datetime.strptime(args.since_date, '%Y-%m-%d')
            since_datetime = date_obj.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=KST)
            logger.info(f"Filtering resources created since: {since_datetime.isoformat()}")
        except ValueError:
            logger.error(f"Invalid date format: {args.since_date}. Expected YYYY-MM-DD")
            return 1
    
    logger.info(f"Starting resource collection test")
    logger.info(f"Target Account ID: {args.account_id}")
    logger.info(f"Regions: {regions}")
    if since_datetime:
        logger.info(f"Since date (KST): {since_datetime.strftime('%Y-%m-%d %H:%M:%S %Z')}")
    
    # 세션 생성
    try:
        if args.local:
            # 로컬 프로필 사용
            logger.info(f"Using local profile: {args.profile or 'default'}")
            session, account_name = create_local_session(args.profile)
            logger.warning("⚠️  Using local profile - resources from YOUR account will be collected!")
        else:
            # Cross-Account Assume Role 사용 (기본)
            logger.info("Using Cross-Account Assume Role")
            session, account_name = create_cross_account_session(args.account_id)
            logger.info(f"✅ Connected to target account: {account_name}")
    except Exception as e:
        logger.error(f"Failed to create session: {str(e)}")
        logger.error("If you want to use local profile, add --local option")
        return 1
    
    # 리소스 수집기 생성
    collector = ResourceCollector(
        session=session,
        account_id=args.account_id,
        account_name=account_name,
        regions=regions,
        max_region_workers=args.region_workers,
        max_resource_workers=args.resource_workers,
        since_datetime=since_datetime  # CloudTrail 기반 필터링
    )
    
    # 수집 실행
    results = collector.collect_all()
    
    # 결과 출력
    print("\n" + "=" * 60)
    print("Collection Results")
    print(f"Account: {account_name} ({args.account_id})")
    if since_datetime:
        print(f"(Filtered: resources created since {args.since_date})")
    print("=" * 60)
    
    for resource_type, data in results.items():
        print(f"  {resource_type}: {len(data)} items")
    
    print("\nOutput files (JSON):")
    for filepath in collector.get_output_files():
        file_size = filepath.stat().st_size
        print(f"  {filepath} ({file_size:,} bytes)")
    
    # Excel 파일 생성
    if args.xlsx:
        print("\nGenerating Excel file...")
        try:
            excel_writer = ExcelWriter()
            excel_writer.load_template()
            excel_writer.write_data(results)
            
            excel_path = collector.output_dir / f"{args.account_id}-resources.xlsx"
            excel_writer.save(str(excel_path))
            excel_writer.close()
            
            file_size = excel_path.stat().st_size
            print(f"  Excel file: {excel_path} ({file_size:,} bytes)")
        except Exception as e:
            logger.error(f"Error generating Excel: {e}")
            print(f"  Error: {e}")
    
    print("=" * 60)
    
    return 0


if __name__ == '__main__':
    sys.exit(main())
